from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .bookings import BookingError, create_booking, create_parcel_from_form
from .db import execute, query
from .util import airport_code, login_required, to_int

bp = Blueprint("parcels", __name__, url_prefix="/items")


@bp.route("/")
def browse():
    """Open delivery requests: what travellers browse to find items on their route."""
    frm, to = airport_code(request.args.get("from")), airport_code(request.args.get("to"))
    sql = """SELECT p.*, u.name AS sender_name FROM parcels p JOIN users u ON u.id = p.user_id
             WHERE p.status = 'open' AND u.is_blocked = 0 AND (p.needed_by IS NULL OR p.needed_by >= date('now'))"""
    args = []
    if frm:
        sql += " AND p.from_code = ?"; args.append(frm)
    if to:
        sql += " AND p.to_code = ?"; args.append(to)
    parcels = query(sql + " ORDER BY p.id DESC LIMIT 100", args)
    return render_template("parcels/browse.html", parcels=parcels, frm=frm, to=to)


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    if request.method == "POST":
        try:
            p = create_parcel_from_form(request.form, g.user["id"])
        except BookingError as e:
            flash(str(e), "error")
            return render_template("parcels/new.html", form=request.form), 400
        n = query("""SELECT COUNT(*) AS n FROM trips WHERE status='verified' AND from_code=? AND to_code=?
                     AND depart_date >= date('now')""", (p["from_code"], p["to_code"]), one=True)["n"]
        flash("Item listed. %s" % ("%d verified traveller%s on this route. Send them a request!" % (n, "" if n == 1 else "s")
                                   if n else "Travellers on this route will see it and can offer to carry it."), "success")
        return redirect(url_for("parcels.detail", parcel_id=p["id"]))
    return render_template("parcels/new.html", form=request.args)


@bp.route("/<int:parcel_id>")
def detail(parcel_id):
    p = query("SELECT p.*, u.name AS sender_name FROM parcels p JOIN users u ON u.id = p.user_id WHERE p.id = ?",
              (parcel_id,), one=True)
    if not p:
        abort(404)
    is_owner = g.user and g.user["id"] == p["user_id"]
    if p["status"] != "open" and not is_owner and not (g.user and g.user["is_admin"]):
        abort(404)
    matching_trips, my_trips, bookings = [], [], []
    if is_owner:
        # No 'needed by' date means any future trip qualifies.
        by = p["needed_by"] or "9999-12-31"
        matching_trips = query("""SELECT t.*, u.name AS traveler_name FROM trips t JOIN users u ON u.id = t.user_id
                                  WHERE t.status='verified' AND t.from_code=? AND t.to_code=? AND t.depart_date >= date('now')
                                  AND t.depart_date <= ? AND t.user_id != ? ORDER BY t.depart_date LIMIT 20""",
                               (p["from_code"], p["to_code"], by, g.user["id"]))
        bookings = query("""SELECT b.*, u.name AS traveler_name, t.depart_date FROM bookings b
                            JOIN users u ON u.id = b.traveler_id JOIN trips t ON t.id = b.trip_id
                            WHERE b.parcel_id = ? ORDER BY b.id DESC""", (parcel_id,))
    elif g.user:
        my_trips = query("""SELECT * FROM trips WHERE user_id = ? AND status = 'verified' AND from_code = ? AND to_code = ?
                            AND depart_date >= date('now') AND depart_date <= ? ORDER BY depart_date""",
                         (g.user["id"], p["from_code"], p["to_code"], p["needed_by"] or "9999-12-31"))
    return render_template("parcels/detail.html", p=p, is_owner=is_owner, matching_trips=matching_trips,
                           my_trips=my_trips, bookings=bookings)


@bp.route("/<int:parcel_id>/offer", methods=["POST"])
@login_required
def offer(parcel_id):
    """Traveller offers to carry a sender's item on one of their verified trips."""
    p = query("SELECT * FROM parcels WHERE id = ?", (parcel_id,), one=True)
    trip = query("SELECT * FROM trips WHERE id = ? AND user_id = ?",
                 (to_int(request.form.get("trip_id"), 1), g.user["id"]), one=True)
    if not p or not trip:
        abort(404)
    try:
        bid = create_booking(trip, p, initiated_by="traveler", note=(request.form.get("message") or "").strip()[:500])
    except BookingError as e:
        flash(str(e), "error")
        return redirect(url_for("parcels.detail", parcel_id=parcel_id))
    flash("Offer sent to the sender.", "success")
    return redirect(url_for("bookings.detail", booking_id=bid))


@bp.route("/<int:parcel_id>/close", methods=["POST"])
@login_required
def close(parcel_id):
    p = query("SELECT * FROM parcels WHERE id = ? AND user_id = ?", (parcel_id, g.user["id"]), one=True)
    if not p:
        abort(404)
    if p["status"] == "matched":
        flash("This item is matched with a traveller. Cancel the booking first.", "error")
        return redirect(url_for("parcels.detail", parcel_id=parcel_id))
    execute("UPDATE parcels SET status = 'closed' WHERE id = ?", (parcel_id,))
    from .bookings import add_system_message
    for b in query("SELECT id FROM bookings WHERE parcel_id = ? AND status = 'requested'", (parcel_id,)):
        execute("UPDATE bookings SET status = 'cancelled', updated_at = datetime('now') WHERE id = ?", (b["id"],))
        add_system_message(b["id"], "The sender withdrew this item.")
    flash("Item listing closed.", "info")
    return redirect(url_for("main.dashboard"))
