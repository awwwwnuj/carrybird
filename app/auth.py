from flask import (Blueprint, current_app, flash, g, redirect, render_template,
                   request, session, url_for)

from . import otp
from .db import execute, query
from .util import login_required, mask_phone, normalize_phone, safe_next

bp = Blueprint("auth", __name__)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("main.dashboard"))
    nxt = safe_next(request.values.get("next"))
    if request.method == "POST":
        phone = normalize_phone(request.form.get("phone"))
        channel = request.form.get("channel") if request.form.get("channel") in ("whatsapp", "sms") else "sms"
        if not phone:
            flash("Enter a valid mobile number, e.g. 98765 43210 or +44 7700 900123.", "error")
            return render_template("auth/login.html", next=nxt, phone=request.form.get("phone", "")), 400
        try:
            code = otp.issue(phone, channel)
        except otp.OTPError as e:
            flash(str(e), "error")
            return render_template("auth/login.html", next=nxt, phone=request.form.get("phone", "")), 429
        session["pending_phone"] = phone
        session["pending_channel"] = channel
        if current_app.config["DEV_SHOW_OTP"] and current_app.config["OTP_PROVIDER"] == "console":
            flash("Dev mode: your code is %s" % code, "info")
        return redirect(url_for("auth.verify", next=nxt))
    return render_template("auth/login.html", next=nxt, phone="")


@bp.route("/verify", methods=["GET", "POST"])
def verify():
    phone = session.get("pending_phone")
    nxt = safe_next(request.values.get("next"))
    if not phone:
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        if request.form.get("resend"):
            try:
                code = otp.issue(phone, request.form.get("channel") or session.get("pending_channel", "whatsapp"))
                flash("New code sent.", "info")
                if current_app.config["DEV_SHOW_OTP"] and current_app.config["OTP_PROVIDER"] == "console":
                    flash("Dev mode: your code is %s" % code, "info")
            except otp.OTPError as e:
                flash(str(e), "error")
            return redirect(url_for("auth.verify", next=nxt))
        try:
            otp.verify(phone, request.form.get("code"))
        except otp.OTPError as e:
            flash(str(e), "error")
            return render_template("auth/verify.html", phone=mask_phone(phone), next=nxt), 400

        user = query("SELECT * FROM users WHERE phone = ?", (phone,), one=True)
        if not user:
            uid = execute("INSERT INTO users (phone) VALUES (?)", (phone,))
            user = query("SELECT * FROM users WHERE id = ?", (uid,), one=True)
        if user["is_blocked"]:
            session.clear()
            flash("This account has been suspended. Contact support.", "error")
            return redirect(url_for("main.index"))
        if phone in current_app.config["ADMIN_PHONES"] and not user["is_admin"]:
            execute("UPDATE users SET is_admin = 1 WHERE id = ?", (user["id"],))

        csrf = session.get("csrf")
        session.clear()  # rotate session on login
        session["uid"] = user["id"]
        session["csrf"] = csrf
        session.permanent = True
        if not user["name"]:
            return redirect(url_for("auth.onboarding", next=nxt))
        flash("Welcome back, %s!" % user["name"].split()[0], "success")
        return redirect(nxt or url_for("main.dashboard"))
    return render_template("auth/verify.html", phone=mask_phone(phone), next=nxt,
                           channel=session.get("pending_channel"))


@bp.route("/welcome", methods=["GET", "POST"])
@login_required
def onboarding():
    nxt = safe_next(request.values.get("next"))
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()[:80]
        city = (request.form.get("city") or "").strip()[:80]
        email = (request.form.get("email") or "").strip()[:120]
        if len(name) < 2:
            flash("Please tell us your full name.", "error")
            return render_template("auth/onboarding.html", next=nxt), 400
        if not request.form.get("agree"):
            flash("Please accept the community rules to continue.", "error")
            return render_template("auth/onboarding.html", next=nxt), 400
        execute("UPDATE users SET name = ?, city = ?, email = ? WHERE id = ?", (name, city, email or None, g.user["id"]))
        flash("You're all set, %s." % name.split()[0], "success")
        return redirect(nxt or url_for("main.dashboard"))
    return render_template("auth/onboarding.html", next=nxt)


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Signed out.", "info")
    return redirect(url_for("main.index"))
