"""Back-office: manual ticket verification (v1 stand-in for OCR), users, reports."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .bookings import add_system_message
from .db import execute, query
from .util import admin_required

bp = Blueprint("admin", __name__, url_prefix="/admin")

REJECT_REASONS = [
    "Ticket is unreadable or cropped",
    "Name on ticket doesn't match profile name",
    "Route or date doesn't match the listing",
    "Ticket appears edited or fake",
    "Flight already departed",
]


@bp.route("/")
@admin_required
def queue():
    status = request.args.get("status", "pending")
    if status not in ("pending", "verified", "rejected", "cancelled"):
        status = "pending"
    trips = query("""SELECT t.*, u.name AS traveler_name, u.email FROM trips t JOIN users u ON u.id = t.user_id
                     WHERE t.status = ? ORDER BY CASE WHEN ? = 'pending' THEN t.created_at END ASC, t.id DESC
                     LIMIT 200""", (status, status))
    counts = {r["status"]: r["n"] for r in query("SELECT status, COUNT(*) AS n FROM trips GROUP BY status")}
    open_reports = query("SELECT COUNT(*) AS n FROM reports WHERE status = 'open'", one=True)["n"]
    return render_template("admin/queue.html", trips=trips, status=status, counts=counts, open_reports=open_reports)


@bp.route("/trips/<int:trip_id>", methods=["GET", "POST"])
@admin_required
def review_trip(trip_id):
    trip = query("""SELECT t.*, u.name AS traveler_name, u.email, u.phone, u.created_at AS user_since,
                    (SELECT COUNT(*) FROM trips x WHERE x.user_id = u.id AND x.status='rejected') AS prior_rejections
                    FROM trips t JOIN users u ON u.id = t.user_id WHERE t.id = ?""", (trip_id,), one=True)
    if not trip:
        abort(404)
    if request.method == "POST":
        decision = request.form.get("decision")
        note = (request.form.get("note") or "").strip()[:500]
        if decision == "approve":
            execute("""UPDATE trips SET status='verified', review_note=?, reviewed_by=?, reviewed_at=datetime('now')
                       WHERE id=?""", (note or None, g.user["id"], trip_id))
            flash("Trip #%d verified and now live." % trip_id, "success")
        elif decision == "reject":
            if not note:
                flash("Give the traveller a reason so they can fix and resubmit.", "error")
                return redirect(url_for("admin.review_trip", trip_id=trip_id))
            execute("""UPDATE trips SET status='rejected', review_note=?, reviewed_by=?, reviewed_at=datetime('now')
                       WHERE id=?""", (note, g.user["id"], trip_id))
            for b in query("SELECT id FROM bookings WHERE trip_id = ? AND status IN ('requested')", (trip_id,)):
                execute("UPDATE bookings SET status='cancelled', updated_at=datetime('now') WHERE id=?", (b["id"],))
                add_system_message(b["id"], "This trip failed verification and was withdrawn.")
            flash("Trip #%d rejected." % trip_id, "info")
        else:
            abort(400)
        nxt = query("SELECT id FROM trips WHERE status='pending' ORDER BY created_at LIMIT 1", one=True)
        return redirect(url_for("admin.review_trip", trip_id=nxt["id"]) if nxt else url_for("admin.queue"))
    is_pdf = trip["ticket_path"].lower().endswith(".pdf")
    return render_template("admin/review.html", trip=trip, is_pdf=is_pdf, reasons=REJECT_REASONS)


@bp.route("/users")
@admin_required
def users():
    q = (request.args.get("q") or "").strip()
    sql = """SELECT u.*, (SELECT COUNT(*) FROM trips t WHERE t.user_id=u.id) AS n_trips,
                    (SELECT COUNT(*) FROM parcels p WHERE p.user_id=u.id) AS n_parcels,
                    (SELECT COUNT(*) FROM reports r WHERE r.reported_user_id=u.id) AS n_reports
             FROM users u"""
    args = ()
    if q:
        sql += " WHERE u.email LIKE ? OR u.name LIKE ? OR u.phone LIKE ?"
        args = ("%" + q + "%",) * 3
    return render_template("admin/users.html", users=query(sql + " ORDER BY u.id DESC LIMIT 200", args), q=q)


@bp.route("/users/<int:user_id>/block", methods=["POST"])
@admin_required
def block(user_id):
    if user_id == g.user["id"]:
        abort(400)
    blocked = 1 if request.form.get("block") == "1" else 0
    execute("UPDATE users SET is_blocked = ? WHERE id = ?", (blocked, user_id))
    if blocked:
        execute("UPDATE trips SET status='cancelled' WHERE user_id=? AND status IN ('pending','verified')", (user_id,))
        execute("UPDATE parcels SET status='closed' WHERE user_id=? AND status='open'", (user_id,))
    flash("User %s." % ("blocked" if blocked else "unblocked"), "info")
    return redirect(request.referrer or url_for("admin.users"))


@bp.route("/reports")
@admin_required
def reports():
    rows = query("""SELECT r.*, a.name AS reporter_name, b.name AS reported_name, b.id AS reported_id
                    FROM reports r JOIN users a ON a.id = r.reporter_id LEFT JOIN users b ON b.id = r.reported_user_id
                    ORDER BY r.status = 'open' DESC, r.id DESC LIMIT 200""")
    return render_template("admin/reports.html", reports=rows)


@bp.route("/reports/<int:report_id>/resolve", methods=["POST"])
@admin_required
def resolve(report_id):
    execute("UPDATE reports SET status='resolved' WHERE id=?", (report_id,))
    return redirect(url_for("admin.reports"))
