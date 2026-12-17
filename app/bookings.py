"""Bookings: the match between one parcel (sender) and one trip (traveller).

Lifecycle:
  requested --(other party accepts)--> accepted --(traveller)--> picked_up
            --(traveller enters recipient's handover code)--> delivered
  requested --> declined | cancelled        accepted/picked_up --> cancelled (with reason)
"""
import secrets
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .constants import CATEGORIES
from .db import execute, query
from .util import airport_code, login_required, to_float, to_int

bp = Blueprint("bookings", __name__, url_prefix="/bookings")

ACTIVE = ("requested", "accepted", "picked_up")


class BookingError(Exception):
    pass


def add_system_message(booking_id, body):
    execute("INSERT INTO messages (booking_id, user_id, body) VALUES (?, NULL, ?)", (booking_id, body))


def create_parcel_from_form(form, user_id, default_route=None):
    frm = airport_code(form.get("from")) or (default_route and default_route[0])
    to = airport_code(form.get("to")) or (default_route and default_route[1])
    title = (form.get("title") or "").strip()[:100]
    category = form.get("category")
    weight = to_float(form.get("weight_kg"), 0.05, 50)
    needed_by = form.get("needed_by") or None
    if not frm or not to or frm == to:
        raise BookingError("Pick valid, different from/to airports.")
    if len(title) < 3:
        raise BookingError("Give your item a short title (e.g. 'iPhone 16 in sealed box').")
    if category not in CATEGORIES:
        raise BookingError("Choose a category for the item.")
    if weight is None:
        raise BookingError("Weight must be between 0.05 and 50 kg.")
    if needed_by and needed_by < date.today().isoformat():
        raise BookingError("The 'needed by' date is in the past.")
    if not form.get("declare"):
        raise BookingError("Please confirm the item is legal, not prohibited, and can be inspected by the traveller.")
    pid = execute("""INSERT INTO parcels (user_id, from_code, to_code, needed_by, category, title, description,
                     weight_kg, declared_value, reward) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                  (user_id, frm, to, needed_by, category, title, (form.get("description") or "").strip()[:1000],
                   weight, to_int(form.get("declared_value"), 0), to_int(form.get("reward"), 0)))
    return query("SELECT * FROM parcels WHERE id = ?", (pid,), one=True)


def create_booking(trip, parcel, initiated_by, note=""):
    if trip["status"] != "verified":
        raise BookingError("This trip isn't verified yet.")
    if trip["depart_date"] < date.today().isoformat():
        raise BookingError("This trip has already departed.")
    if trip["user_id"] == parcel["user_id"]:
        raise BookingError("You can't book your own trip.")
    if parcel["status"] != "open":
        raise BookingError("That item is no longer open for matching.")
    if (trip["from_code"], trip["to_code"]) != (parcel["from_code"], parcel["to_code"]):
        raise BookingError("The item's route doesn't match this trip.")
    if parcel["needed_by"] and trip["depart_date"] > parcel["needed_by"]:
        raise BookingError("This trip departs after the item's 'needed by' date.")
    if parcel["category"] not in trip["categories"].split(","):
        raise BookingError("The traveller isn't accepting '%s' on this trip." % CATEGORIES[parcel["category"]])
    free = query("""SELECT t.capacity_kg - COALESCE(SUM(p.weight_kg), 0) AS free FROM trips t
                    LEFT JOIN bookings b ON b.trip_id = t.id AND b.status IN ('accepted','picked_up','delivered')
                    LEFT JOIN parcels p ON p.id = b.parcel_id WHERE t.id = ? GROUP BY t.id, t.capacity_kg""", (trip["id"],), one=True)["free"]
    if parcel["weight_kg"] > free + 1e-9:
        raise BookingError("Not enough spare capacity on this trip (%.1f kg left)." % free)
    dup = query("SELECT id FROM bookings WHERE trip_id = ? AND parcel_id = ? AND status IN ('requested','accepted','picked_up')",
                (trip["id"], parcel["id"]), one=True)
    if dup:
        raise BookingError("There's already an active request for this item on this trip.")
    price = parcel["reward"]
    if price is None and trip["price_per_kg"]:
        price = int(round(trip["price_per_kg"] * parcel["weight_kg"]))
    bid = execute("""INSERT INTO bookings (trip_id, parcel_id, sender_id, traveler_id, initiated_by, price)
                     VALUES (?,?,?,?,?,?)""",
                  (trip["id"], parcel["id"], parcel["user_id"], trip["user_id"], initiated_by, price))
    who = "Sender" if initiated_by == "sender" else "Traveller"
    add_system_message(bid, "%s sent a request to carry \"%s\" (%.1f kg)." % (who, parcel["title"], parcel["weight_kg"]))
    if note:
        execute("INSERT INTO messages (booking_id, user_id, body) VALUES (?,?,?)", (bid, g.user["id"], note))
    return bid


def _load(booking_id):
    b = query("""SELECT b.*, p.title, p.category, p.description, p.weight_kg, p.declared_value, p.needed_by,
                        t.from_code, t.to_code, t.depart_date, t.airline, t.flight_no, t.capacity_kg,
                        s.name AS sender_name, s.phone AS sender_phone, s.email AS sender_email,
                        tr.name AS traveler_name, tr.phone AS traveler_phone, tr.email AS traveler_email
                 FROM bookings b JOIN parcels p ON p.id = b.parcel_id JOIN trips t ON t.id = b.trip_id
                 JOIN users s ON s.id = b.sender_id JOIN users tr ON tr.id = b.traveler_id
                 WHERE b.id = ?""", (booking_id,), one=True)
    if not b:
        abort(404)
    if g.user["id"] not in (b["sender_id"], b["traveler_id"]) and not g.user["is_admin"]:
        abort(404)
    return b


@bp.route("/")
@login_required
def index():
    return redirect(url_for("main.dashboard") + "#bookings")


@bp.route("/<int:booking_id>")
@login_required
def detail(booking_id):
    b = _load(booking_id)
    msgs = query("""SELECT m.*, u.name FROM messages m LEFT JOIN users u ON u.id = m.user_id
                    WHERE m.booking_id = ? ORDER BY m.id""", (booking_id,))
    my_review = query("SELECT * FROM reviews WHERE booking_id = ? AND reviewer_id = ?",
                      (booking_id, g.user["id"]), one=True)
    role = "sender" if g.user["id"] == b["sender_id"] else ("traveler" if g.user["id"] == b["traveler_id"] else "admin")
    return render_template("bookings/detail.html", b=b, msgs=msgs, role=role, my_review=my_review)


@bp.route("/<int:booking_id>/action", methods=["POST"])
@login_required
def action(booking_id):
    b = _load(booking_id)
    act = request.form.get("action")
    uid = g.user["id"]
    is_sender, is_traveler = uid == b["sender_id"], uid == b["traveler_id"]
    responder_is_me = (b["initiated_by"] == "sender" and is_traveler) or (b["initiated_by"] == "traveler" and is_sender)
    name = g.user["name"].split()[0]

    def set_status(st, msg):
        execute("UPDATE bookings SET status = ?, updated_at = datetime('now') WHERE id = ?", (st, booking_id))
        add_system_message(booking_id, msg)

    if act == "accept" and b["status"] == "requested" and responder_is_me:
        trip = query("SELECT * FROM trips WHERE id = ?", (b["trip_id"],), one=True)
        free = query("""SELECT t.capacity_kg - COALESCE(SUM(p.weight_kg), 0) AS free FROM trips t
                        LEFT JOIN bookings x ON x.trip_id = t.id AND x.status IN ('accepted','picked_up','delivered')
                        LEFT JOIN parcels p ON p.id = x.parcel_id WHERE t.id = ? GROUP BY t.id, t.capacity_kg""", (trip["id"],), one=True)["free"]
        if b["weight_kg"] > free + 1e-9:
            flash("Not enough capacity left on this trip to accept (%.1f kg free)." % free, "error")
            return redirect(url_for("bookings.detail", booking_id=booking_id))
        parcel = query("SELECT status FROM parcels WHERE id = ?", (b["parcel_id"],), one=True)
        if parcel["status"] != "open":
            flash("This item has already been matched with another traveller.", "error")
            return redirect(url_for("bookings.detail", booking_id=booking_id))
        code = "%04d" % secrets.randbelow(10000)
        execute("UPDATE bookings SET handover_code = ? WHERE id = ?", (code, booking_id))
        execute("UPDATE parcels SET status = 'matched' WHERE id = ?", (b["parcel_id"],))
        set_status("accepted", "%s accepted. Contact details are now shared, so arrange the hand-off." % name)
        # Other pending requests for the same parcel are no longer needed.
        for o in query("SELECT id FROM bookings WHERE parcel_id = ? AND id != ? AND status = 'requested'",
                       (b["parcel_id"], booking_id)):
            execute("UPDATE bookings SET status = 'cancelled', updated_at = datetime('now') WHERE id = ?", (o["id"],))
            add_system_message(o["id"], "This item was matched with another traveller.")
        flash("Accepted! You can now see each other's contact details.", "success")
    elif act == "decline" and b["status"] == "requested" and responder_is_me:
        set_status("declined", "%s declined the request." % name)
        flash("Request declined.", "info")
    elif act == "cancel" and b["status"] in ACTIVE and (is_sender or is_traveler):
        reason = (request.form.get("reason") or "").strip()[:300]
        if b["status"] != "requested" and not reason:
            flash("Please give a short reason. The other person is counting on you.", "error")
            return redirect(url_for("bookings.detail", booking_id=booking_id))
        set_status("cancelled", "%s cancelled.%s" % (name, (" Reason: " + reason) if reason else ""))
        if b["status"] != "requested":
            execute("UPDATE parcels SET status = 'open' WHERE id = ? AND status = 'matched'", (b["parcel_id"],))
        flash("Booking cancelled.", "info")
    elif act == "pickup" and b["status"] == "accepted" and is_traveler:
        set_status("picked_up", "%s collected the item and inspected it." % name)
        flash("Marked as picked up. Have a safe flight!", "success")
    elif act == "deliver" and b["status"] == "picked_up" and is_traveler:
        if (request.form.get("code") or "").strip() != b["handover_code"]:
            flash("That handover code is incorrect. Ask the recipient for the 4-digit code the sender shared.", "error")
            return redirect(url_for("bookings.detail", booking_id=booking_id))
        set_status("delivered", "Delivered and confirmed with the handover code.")
        execute("UPDATE parcels SET status = 'closed' WHERE id = ?", (b["parcel_id"],))
        flash("Delivered! Please leave a review.", "success")
    else:
        flash("That action isn't available right now.", "error")
    return redirect(url_for("bookings.detail", booking_id=booking_id))


@bp.route("/<int:booking_id>/message", methods=["POST"])
@login_required
def message(booking_id):
    b = _load(booking_id)
    body = (request.form.get("body") or "").strip()[:1000]
    if body and g.user["id"] in (b["sender_id"], b["traveler_id"]):
        execute("INSERT INTO messages (booking_id, user_id, body) VALUES (?,?,?)", (booking_id, g.user["id"], body))
        execute("UPDATE bookings SET updated_at = datetime('now') WHERE id = ?", (booking_id,))
    return redirect(url_for("bookings.detail", booking_id=booking_id) + "#chat")


@bp.route("/<int:booking_id>/review", methods=["POST"])
@login_required
def review(booking_id):
    b = _load(booking_id)
    if b["status"] != "delivered" or g.user["id"] not in (b["sender_id"], b["traveler_id"]):
        abort(400)
    rating = to_int(request.form.get("rating"), 1, 5)
    if not rating:
        flash("Pick a rating from 1 to 5.", "error")
        return redirect(url_for("bookings.detail", booking_id=booking_id))
    other = b["traveler_id"] if g.user["id"] == b["sender_id"] else b["sender_id"]
    execute("INSERT INTO reviews (booking_id, reviewer_id, reviewee_id, rating, comment) VALUES (?,?,?,?,?) "
            "ON CONFLICT (booking_id, reviewer_id) DO NOTHING",
            (booking_id, g.user["id"], other, rating, (request.form.get("comment") or "").strip()[:500]))
    flash("Thanks for the review!", "success")
    return redirect(url_for("bookings.detail", booking_id=booking_id))


@bp.route("/<int:booking_id>/report", methods=["POST"])
@login_required
def report(booking_id):
    b = _load(booking_id)
    reason = (request.form.get("reason") or "").strip()[:1000]
    if not reason:
        flash("Tell us what happened.", "error")
        return redirect(url_for("bookings.detail", booking_id=booking_id))
    other = b["traveler_id"] if g.user["id"] == b["sender_id"] else b["sender_id"]
    execute("INSERT INTO reports (reporter_id, booking_id, reported_user_id, reason) VALUES (?,?,?,?)",
            (g.user["id"], booking_id, other, reason))
    flash("Report sent to our trust & safety team. We'll get back to you.", "info")
    return redirect(url_for("bookings.detail", booking_id=booking_id))
