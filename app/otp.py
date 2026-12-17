"""One-time login codes sent by email.

Delivery (set EMAIL_PROVIDER):
  console - development: logs the code (and shows it on screen when DEV_SHOW_OTP=1)
  smtp    - any SMTP server, e.g. Gmail (smtp.gmail.com:587 + an App Password)
"""
import hashlib
import hmac
import logging
import secrets
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage

from flask import current_app

from .db import execute, query

log = logging.getLogger(__name__)

OTP_TTL_MINUTES = 10
MAX_ATTEMPTS = 5
RESEND_COOLDOWN_SECONDS = 30
MAX_SENDS_PER_HOUR = 5


class OTPError(Exception):
    pass


def _now():
    return datetime.utcnow()


def _fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _hash(email, code):
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, ("%s:%s" % (email, code)).encode(), hashlib.sha256).hexdigest()


def issue(email):
    """Create and email a code. Returns the code (callers only show it in dev)."""
    recent = query(
        "SELECT created_at FROM login_codes WHERE email = ? AND created_at > ? ORDER BY id DESC",
        (email, _fmt(_now() - timedelta(hours=1))),
    )
    if len(recent) >= MAX_SENDS_PER_HOUR:
        raise OTPError("Too many codes requested. Try again in an hour.")
    if recent:
        last = datetime.strptime(recent[0]["created_at"], "%Y-%m-%d %H:%M:%S")
        wait = RESEND_COOLDOWN_SECONDS - int((_now() - last).total_seconds())
        if wait > 0:
            raise OTPError("Please wait %d seconds before requesting another code." % wait)

    code = "%06d" % secrets.randbelow(1000000)
    execute("UPDATE login_codes SET consumed = 1 WHERE email = ? AND consumed = 0", (email,))
    row_id = execute(
        "INSERT INTO login_codes (email, code_hash, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (email, _hash(email, code), _fmt(_now() + timedelta(minutes=OTP_TTL_MINUTES)), _fmt(_now())),
    )
    try:
        _deliver(email, code)
    except OTPError:
        # Nothing reached the user, so don't count this send toward cooldown/hourly limits.
        execute("DELETE FROM login_codes WHERE id = ?", (row_id,))
        raise
    return code


def verify(email, code):
    row = query(
        "SELECT * FROM login_codes WHERE email = ? AND consumed = 0 ORDER BY id DESC LIMIT 1",
        (email,), one=True,
    )
    if not row:
        raise OTPError("No active code. Request a new one.")
    if row["expires_at"] < _fmt(_now()):
        raise OTPError("That code has expired. Request a new one.")
    if row["attempts"] >= MAX_ATTEMPTS:
        raise OTPError("Too many wrong attempts. Request a new code.")
    if not hmac.compare_digest(row["code_hash"], _hash(email, (code or "").strip())):
        execute("UPDATE login_codes SET attempts = attempts + 1 WHERE id = ?", (row["id"],))
        left = MAX_ATTEMPTS - row["attempts"] - 1
        raise OTPError("Wrong code. %d attempt%s left." % (left, "" if left == 1 else "s"))
    execute("UPDATE login_codes SET consumed = 1 WHERE id = ?", (row["id"],))
    return True


# ---------------------------------------------------------------- delivery

def _deliver(email, code):
    if current_app.config["EMAIL_PROVIDER"] == "smtp":
        _send_smtp(email, code)
    else:
        log.warning("[login code, console] %s -> %s", email, code)
        print("\n  >>> Login code for %s: %s\n" % (email, code), flush=True)


def _send_smtp(email, code):
    cfg = current_app.config
    msg = EmailMessage()
    msg["Subject"] = "%s is your CarryBird sign-in code" % code
    msg["From"] = cfg["SMTP_FROM"] or cfg["SMTP_USER"]
    msg["To"] = email
    msg.set_content(
        "Your CarryBird sign-in code is %s\n\nIt expires in %d minutes. If you didn't try to sign in, "
        "you can ignore this email." % (code, OTP_TTL_MINUTES)
    )
    msg.add_alternative(
        '<div style="font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:420px">'
        "<p>Your CarryBird sign-in code is</p>"
        '<p style="font-size:32px;font-weight:700;letter-spacing:6px;margin:8px 0">%s</p>'
        '<p style="color:#6b778c">It expires in %d minutes. If you didn\'t try to sign in, ignore this email.</p>'
        "</div>" % (code, OTP_TTL_MINUTES),
        subtype="html",
    )
    try:
        port = int(cfg["SMTP_PORT"])
        ctx = ssl.create_default_context()
        if port == 465:
            server = smtplib.SMTP_SSL(cfg["SMTP_HOST"], port, timeout=15, context=ctx)
        else:
            server = smtplib.SMTP(cfg["SMTP_HOST"], port, timeout=15)
            server.starttls(context=ctx)
        with server:
            if cfg["SMTP_USER"]:
                server.login(cfg["SMTP_USER"], cfg["SMTP_PASSWORD"])
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        log.error("SMTP send failed: %r", e)
        raise OTPError("We couldn't send the email right now. Try again shortly, or continue with Google.")
