from flask import (Blueprint, current_app, flash, g, redirect, render_template,
                   request, session, url_for)

from . import google_auth, otp
from .db import execute, query
from .util import login_required, mask_email, normalize_email, normalize_phone, safe_next

bp = Blueprint("auth", __name__)


def _show_dev_code(code):
    if current_app.config["DEV_SHOW_OTP"] and current_app.config["EMAIL_PROVIDER"] == "console":
        flash("Dev mode: your code is %s" % code, "info")


def _sign_in(email, name=None, google_sub=None, nxt=None):
    """Find or create the user for a verified email and start a session."""
    user = None
    if google_sub:
        user = query("SELECT * FROM users WHERE google_sub = ?", (google_sub,), one=True)
    if not user:
        user = query("SELECT * FROM users WHERE email = ?", (email,), one=True)
    if not user:
        uid = execute("INSERT INTO users (email, name, google_sub) VALUES (?, ?, ?)",
                      (email, None, google_sub))
        user = query("SELECT * FROM users WHERE id = ?", (uid,), one=True)
    elif google_sub and not user["google_sub"]:
        execute("UPDATE users SET google_sub = ? WHERE id = ?", (google_sub, user["id"]))
    if user["is_blocked"]:
        session.clear()
        flash("This account has been suspended. Contact support.", "error")
        return redirect(url_for("main.index"))
    if user["email"] in current_app.config["ADMIN_EMAILS"] and not user["is_admin"]:
        execute("UPDATE users SET is_admin = 1 WHERE id = ?", (user["id"],))

    csrf = session.get("csrf")
    session.clear()  # rotate session on login
    session["uid"] = user["id"]
    session["csrf"] = csrf
    session.permanent = True
    if not user["name"]:
        if name:
            session["suggested_name"] = name
        return redirect(url_for("auth.onboarding", next=nxt))
    flash("Welcome back, %s!" % user["name"].split()[0], "success")
    return redirect(nxt or url_for("main.dashboard"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("main.dashboard"))
    nxt = safe_next(request.values.get("next"))
    if request.method == "POST":
        email = normalize_email(request.form.get("email"))
        if not email:
            flash("Enter a valid email address.", "error")
            return render_template("auth/login.html", next=nxt, email=request.form.get("email", "")), 400
        try:
            code = otp.issue(email)
        except otp.OTPError as e:
            flash(str(e), "error")
            return render_template("auth/login.html", next=nxt, email=request.form.get("email", "")), 429
        session["pending_email"] = email
        _show_dev_code(code)
        return redirect(url_for("auth.verify", next=nxt))
    return render_template("auth/login.html", next=nxt, email="")


@bp.route("/verify", methods=["GET", "POST"])
def verify():
    email = session.get("pending_email")
    nxt = safe_next(request.values.get("next"))
    if not email:
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        if request.form.get("resend"):
            try:
                _show_dev_code(otp.issue(email))
                flash("New code sent.", "info")
            except otp.OTPError as e:
                flash(str(e), "error")
            return redirect(url_for("auth.verify", next=nxt))
        try:
            otp.verify(email, request.form.get("code"))
        except otp.OTPError as e:
            flash(str(e), "error")
            return render_template("auth/verify.html", email=mask_email(email), next=nxt), 400
        return _sign_in(email, nxt=nxt)
    return render_template("auth/verify.html", email=mask_email(email), next=nxt)


@bp.route("/auth/google")
def google_start():
    if not google_auth.enabled():
        flash("Google sign-in isn't set up yet. Use the email code instead.", "error")
        return redirect(url_for("auth.login"))
    return redirect(google_auth.authorization_url(safe_next(request.args.get("next"))))


@bp.route("/auth/google/callback")
def google_callback():
    if request.args.get("error"):
        flash("Google sign-in was cancelled.", "info")
        return redirect(url_for("auth.login"))
    nxt = safe_next(session.get("google_next"))
    try:
        info = google_auth.fetch_user(request.args.get("code"), request.args.get("state"))
    except google_auth.GoogleAuthError as e:
        flash(str(e), "error")
        return redirect(url_for("auth.login"))
    return _sign_in(info["email"], name=info["name"], google_sub=info["sub"], nxt=nxt)


@bp.route("/welcome", methods=["GET", "POST"])
@login_required
def onboarding():
    nxt = safe_next(request.values.get("next"))
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()[:80]
        city = (request.form.get("city") or "").strip()[:80]
        raw_phone = (request.form.get("phone") or "").strip()
        phone = normalize_phone(raw_phone) if raw_phone else None
        if len(name) < 2:
            flash("Please tell us your full name.", "error")
            return render_template("auth/onboarding.html", next=nxt), 400
        if raw_phone and not phone:
            flash("That phone number doesn't look right. Include the country code, e.g. +91 98765 43210.", "error")
            return render_template("auth/onboarding.html", next=nxt), 400
        if not request.form.get("agree"):
            flash("Please accept the community rules to continue.", "error")
            return render_template("auth/onboarding.html", next=nxt), 400
        execute("UPDATE users SET name = ?, city = ?, phone = ? WHERE id = ?", (name, city, phone, g.user["id"]))
        session.pop("suggested_name", None)
        flash("You're all set, %s." % name.split()[0], "success")
        return redirect(nxt or url_for("main.dashboard"))
    return render_template("auth/onboarding.html", next=nxt, suggested_name=session.get("suggested_name", ""))


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Signed out.", "info")
    return redirect(url_for("main.index"))
