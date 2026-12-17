from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .db import execute, query
from .util import airport_code, completed_count, login_required, normalize_phone, user_rating

bp = Blueprint("main", __name__)

TRIP_PUBLIC_SQL = """
SELECT t.id, t.from_code, t.to_code, t.depart_date, t.airline, t.capacity_kg, t.categories,
       t.price_per_kg, t.notes, t.user_id, u.name AS traveler_name,
       (SELECT ROUND(AVG(rating),1) FROM reviews r WHERE r.reviewee_id = u.id) AS rating,
       (SELECT COUNT(*) FROM reviews r WHERE r.reviewee_id = u.id) AS n_reviews,
       t.capacity_kg - COALESCE((SELECT SUM(p.weight_kg) FROM bookings b JOIN parcels p ON p.id = b.parcel_id
              WHERE b.trip_id = t.id AND b.status IN ('accepted','picked_up','delivered')), 0) AS free_kg
FROM trips t JOIN users u ON u.id = t.user_id
WHERE t.status = 'verified' AND u.is_blocked = 0 AND t.depart_date >= date('now')
"""


@bp.route("/")
def index():
    recent = query(TRIP_PUBLIC_SQL + " ORDER BY t.depart_date LIMIT 6")
    stats = query("""SELECT (SELECT COUNT(*) FROM trips WHERE status='verified' AND depart_date >= date('now')) AS trips,
                            (SELECT COUNT(*) FROM parcels WHERE status='open') AS parcels,
                            (SELECT COUNT(*) FROM bookings WHERE status='delivered') AS delivered""", one=True)
    return render_template("index.html", recent=recent, stats=stats)


@bp.route("/search")
def search():
    frm = airport_code(request.args.get("from"))
    to = airport_code(request.args.get("to"))
    on_or_after = request.args.get("date") or None
    category = request.args.get("category") or None
    sql, args = TRIP_PUBLIC_SQL, []
    if frm:
        sql += " AND t.from_code = ?"; args.append(frm)
    if to:
        sql += " AND t.to_code = ?"; args.append(to)
    if on_or_after:
        sql += " AND t.depart_date >= ?"; args.append(on_or_after)
    if category:
        sql += " AND (',' || t.categories || ',') LIKE ?"; args.append("%%,%s,%%" % category)
    sql += " ORDER BY t.depart_date LIMIT 100"
    trips = query(sql, args)
    searched = any(request.args.get(k) for k in ("from", "to", "date", "category"))
    if searched and ((request.args.get("from") and not frm) or (request.args.get("to") and not to)):
        flash("We didn't recognise one of the airports. Pick from the suggestions (e.g. 'Delhi (DEL)').", "error")
    return render_template("search.html", trips=trips, frm=frm, to=to, date=on_or_after,
                           category=category, searched=searched)


@bp.route("/dashboard")
@login_required
def dashboard():
    uid = g.user["id"]
    trips = query("SELECT * FROM trips WHERE user_id = ? ORDER BY depart_date DESC LIMIT 20", (uid,))
    parcels = query("SELECT * FROM parcels WHERE user_id = ? ORDER BY id DESC LIMIT 20", (uid,))
    bookings = query("""
        SELECT b.*, p.title, p.weight_kg, t.from_code, t.to_code, t.depart_date,
               s.name AS sender_name, tr.name AS traveler_name
        FROM bookings b JOIN parcels p ON p.id = b.parcel_id JOIN trips t ON t.id = b.trip_id
        JOIN users s ON s.id = b.sender_id JOIN users tr ON tr.id = b.traveler_id
        WHERE (b.sender_id = ? OR b.traveler_id = ?) ORDER BY b.updated_at DESC LIMIT 30""", (uid, uid))
    needs_action = [b for b in bookings if b["status"] == "requested" and (
        (b["initiated_by"] == "sender" and b["traveler_id"] == uid) or
        (b["initiated_by"] == "traveler" and b["sender_id"] == uid))]
    return render_template("dashboard.html", trips=trips, parcels=parcels, bookings=bookings,
                           needs_action=needs_action)


@bp.route("/me", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()[:80]
        raw_phone = (request.form.get("phone") or "").strip()
        phone = normalize_phone(raw_phone) if raw_phone else None
        if len(name) < 2:
            flash("Name is required.", "error")
        elif raw_phone and not phone:
            flash("That phone number doesn't look right. Include the country code, e.g. +91 98765 43210.", "error")
        else:
            # Email is the verified sign-in identity, so it isn't editable here.
            execute("UPDATE users SET name = ?, city = ?, phone = ? WHERE id = ?",
                    (name, (request.form.get("city") or "").strip()[:80], phone, g.user["id"]))
            flash("Profile updated.", "success")
            return redirect(url_for("main.profile"))
    return render_template("profile.html", rating=user_rating(g.user["id"]),
                           completed=completed_count(g.user["id"]))


@bp.route("/u/<int:user_id>")
def public_profile(user_id):
    u = query("SELECT id, name, city, created_at FROM users WHERE id = ? AND is_blocked = 0", (user_id,), one=True)
    if not u:
        return render_template("error.html", code=404, message="User not found."), 404
    reviews = query("""SELECT r.*, u.name AS reviewer_name FROM reviews r JOIN users u ON u.id = r.reviewer_id
                       WHERE r.reviewee_id = ? ORDER BY r.id DESC LIMIT 20""", (user_id,))
    return render_template("public_profile.html", u=u, reviews=reviews, rating=user_rating(user_id),
                           completed=completed_count(user_id))


@bp.route("/how-it-works")
def how():
    return render_template("how.html")
