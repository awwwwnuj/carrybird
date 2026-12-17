import os
from datetime import date

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template,
                   Response, request, url_for)

from .bookings import BookingError, create_booking, create_parcel_from_form
from .constants import CATEGORIES
from .db import execute, query
from .main import TRIP_PUBLIC_SQL
from .util import airport_code, login_required, save_upload, to_float, to_int, user_rating

bp = Blueprint("trips", __name__, url_prefix="/trips")


def _free_kg(trip_id):
    r = query("""SELECT t.capacity_kg - COALESCE(SUM(p.weight_kg), 0) AS free
                 FROM trips t LEFT JOIN bookings b ON b.trip_id = t.id AND b.status IN ('accepted','picked_up','delivered')
                 LEFT JOIN parcels p ON p.id = b.parcel_id WHERE t.id = ? GROUP BY t.id, t.capacity_kg""", (trip_id,), one=True)
    return r["free"] if r else 0


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    form = request.form
    if request.method == "POST":
        errors = []
        frm, to = airport_code(form.get("from")), airport_code(form.get("to"))
        if not frm or not to:
            errors.append("Pick both airports from the list.")
        elif frm == to:
            errors.append("Departure and arrival airports must differ.")
        depart = form.get("depart_date") or ""
        if not depart or depart < date.today().isoformat():
            errors.append("Departure date must be today or later.")
        capacity = to_float(form.get("capacity_kg"), 0.1, 50)
        if capacity is None:
            errors.append("Spare capacity must be between 0.1 and 50 kg.")
        cats = [c for c in form.getlist("categories") if c in CATEGORIES]
        if not cats:
            errors.append("Choose at least one kind of item you're willing to carry.")
        price = to_int(form.get("price_per_kg"), 0, 1000000)
        if form.get("price_per_kg") and price is None:
            errors.append("Price per kg must be a whole number.")
        ticket = request.files.get("ticket")
        if not ticket or not ticket.filename:
            errors.append("Upload your ticket or boarding pass so we can verify the trip.")
        if not form.get("declare"):
            errors.append("Please confirm the declaration.")
        stored = None
        if not errors:
            stored, err = save_upload(ticket, "ticket")
            if err:
                errors.append(err)
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("trips/new.html", form=form), 400

        tid = execute("""INSERT INTO trips (user_id, from_code, to_code, depart_date, airline, flight_no, pnr,
                         capacity_kg, categories, price_per_kg, notes, ticket_path, ticket_name)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (g.user["id"], frm, to, depart, (form.get("airline") or "").strip()[:60],
                       (form.get("flight_no") or "").strip().upper()[:12], (form.get("pnr") or "").strip().upper()[:12],
                       capacity, ",".join(cats), price, (form.get("notes") or "").strip()[:500],
                       stored, os.path.basename(ticket.filename)[:120]))
        flash("Trip submitted! Our team will verify your ticket, usually within a few hours. "
              "It goes live as soon as it's approved.", "success")
        return redirect(url_for("trips.detail", trip_id=tid))
    return render_template("trips/new.html", form={})


@bp.route("/<int:trip_id>")
def detail(trip_id):
    trip = query("SELECT t.*, u.name AS traveler_name, u.city AS traveler_city FROM trips t "
                 "JOIN users u ON u.id = t.user_id WHERE t.id = ?", (trip_id,), one=True)
    if not trip:
        abort(404)
    is_owner = g.user and g.user["id"] == trip["user_id"]
    is_admin = g.user and g.user["is_admin"]
    if trip["status"] != "verified" and not (is_owner or is_admin):
        abort(404)
    bookings = []
    if is_owner:
        bookings = query("""SELECT b.*, p.title, p.category, p.weight_kg, p.reward, u.name AS sender_name
                            FROM bookings b JOIN parcels p ON p.id = b.parcel_id JOIN users u ON u.id = b.sender_id
                            WHERE b.trip_id = ? ORDER BY b.id DESC""", (trip_id,))
    my_parcels = []
    if g.user and not is_owner:
        my_parcels = query("""SELECT * FROM parcels WHERE user_id = ? AND status = 'open'
                              AND from_code = ? AND to_code = ? ORDER BY id DESC""",
                           (g.user["id"], trip["from_code"], trip["to_code"]))
    return render_template("trips/detail.html", trip=trip, is_owner=is_owner, bookings=bookings,
                           free_kg=_free_kg(trip_id), rating=user_rating(trip["user_id"]),
                           my_parcels=my_parcels)


@bp.route("/<int:trip_id>/ticket")
@login_required
def ticket(trip_id):
    trip = query("SELECT * FROM trips WHERE id = ?", (trip_id,), one=True)
    if not trip or (trip["user_id"] != g.user["id"] and not g.user["is_admin"]):
        abort(404)
    f = query("SELECT content_type, data FROM uploads WHERE key = ?", (trip["ticket_path"],), one=True)
    if not f:
        abort(404)
    resp = Response(bytes(f["data"]), mimetype=f["content_type"])
    resp.headers["Content-Disposition"] = 'inline; filename="%s"' % (trip["ticket_name"] or "ticket").replace('"', "")
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@bp.route("/<int:trip_id>/cancel", methods=["POST"])
@login_required
def cancel(trip_id):
    trip = query("SELECT * FROM trips WHERE id = ? AND user_id = ?", (trip_id, g.user["id"]), one=True)
    if not trip:
        abort(404)
    active = query("SELECT id FROM bookings WHERE trip_id = ? AND status IN ('accepted','picked_up')", (trip_id,))
    if active:
        flash("You have accepted items on this trip. Cancel those bookings first so senders are informed.", "error")
        return redirect(url_for("trips.detail", trip_id=trip_id))
    execute("UPDATE trips SET status = 'cancelled' WHERE id = ?", (trip_id,))
    from .bookings import add_system_message
    for b in query("SELECT id FROM bookings WHERE trip_id = ? AND status = 'requested'", (trip_id,)):
        execute("UPDATE bookings SET status = 'cancelled', updated_at = datetime('now') WHERE id = ?", (b["id"],))
        add_system_message(b["id"], "The traveller cancelled this trip.")
    flash("Trip cancelled.", "info")
    return redirect(url_for("main.dashboard"))


@bp.route("/<int:trip_id>/request", methods=["POST"])
@login_required
def request_carry(trip_id):
    """Sender asks a traveller to carry an item (existing parcel or a new one)."""
    trip = query("SELECT * FROM trips WHERE id = ?", (trip_id,), one=True)
    if not trip or trip["status"] != "verified":
        abort(404)
    parcel_id = to_int(request.form.get("parcel_id"), 1)
    try:
        if parcel_id:
            parcel = query("SELECT * FROM parcels WHERE id = ? AND user_id = ?", (parcel_id, g.user["id"]), one=True)
            if not parcel:
                abort(404)
        else:
            parcel = create_parcel_from_form(request.form, g.user["id"],
                                             default_route=(trip["from_code"], trip["to_code"]))
        bid = create_booking(trip, parcel, initiated_by="sender",
                             note=(request.form.get("message") or "").strip()[:500])
    except BookingError as e:
        flash(str(e), "error")
        return redirect(url_for("trips.detail", trip_id=trip_id) + "#request")
    flash("Request sent! You'll see the traveller's reply in your bookings.", "success")
    return redirect(url_for("bookings.detail", booking_id=bid))
