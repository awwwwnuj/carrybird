"""One-time-password generation, storage and delivery.

Delivery providers (set OTP_PROVIDER):
  console   - development: logs the code (and shows it on screen when DEV_SHOW_OTP=1)
  whatsapp  - Meta WhatsApp Cloud API, using an approved *authentication* template
  plivo     - Plivo SMS (Message API). Codes are generated and checked here, not by Plivo Verify.
  twilio    - Twilio Programmable SMS

If the user picks a channel whose provider is not configured, we fall back to
whatever OTP_PROVIDER is set to.
"""
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from flask import current_app

from .db import execute, query

log = logging.getLogger(__name__)

OTP_TTL_MINUTES = 5
MAX_ATTEMPTS = 5
RESEND_COOLDOWN_SECONDS = 30
MAX_SENDS_PER_HOUR = 5


class OTPError(Exception):
    pass


def _now():
    return datetime.utcnow()


def _fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _hash(phone, code):
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, ("%s:%s" % (phone, code)).encode(), hashlib.sha256).hexdigest()


def issue(phone, channel):
    """Create and deliver a code. Returns the code (callers only show it in dev)."""
    recent = query(
        "SELECT created_at FROM otp_codes WHERE phone = ? AND created_at > ? ORDER BY id DESC",
        (phone, _fmt(_now() - timedelta(hours=1))),
    )
    if len(recent) >= MAX_SENDS_PER_HOUR:
        raise OTPError("Too many codes requested. Try again in an hour.")
    if recent:
        last = datetime.strptime(recent[0]["created_at"], "%Y-%m-%d %H:%M:%S")
        wait = RESEND_COOLDOWN_SECONDS - int((_now() - last).total_seconds())
        if wait > 0:
            raise OTPError("Please wait %d seconds before requesting another code." % wait)

    code = "%06d" % secrets.randbelow(1000000)
    # Invalidate older codes, then store the new one.
    execute("UPDATE otp_codes SET consumed = 1 WHERE phone = ? AND consumed = 0", (phone,))
    row_id = execute(
        "INSERT INTO otp_codes (phone, code_hash, channel, expires_at, created_at) VALUES (?, ?, ?, ?, ?)",
        (phone, _hash(phone, code), channel, _fmt(_now() + timedelta(minutes=OTP_TTL_MINUTES)), _fmt(_now())),
    )
    try:
        _deliver(phone, code, channel)
    except OTPError:
        # Nothing reached the user, so don't count this send toward cooldown/hourly limits.
        execute("DELETE FROM otp_codes WHERE id = ?", (row_id,))
        raise
    return code


def verify(phone, code):
    row = query(
        "SELECT * FROM otp_codes WHERE phone = ? AND consumed = 0 ORDER BY id DESC LIMIT 1",
        (phone,), one=True,
    )
    if not row:
        raise OTPError("No active code. Request a new one.")
    if row["expires_at"] < _fmt(_now()):
        raise OTPError("That code has expired. Request a new one.")
    if row["attempts"] >= MAX_ATTEMPTS:
        raise OTPError("Too many wrong attempts. Request a new code.")
    if not hmac.compare_digest(row["code_hash"], _hash(phone, (code or "").strip())):
        execute("UPDATE otp_codes SET attempts = attempts + 1 WHERE id = ?", (row["id"],))
        left = MAX_ATTEMPTS - row["attempts"] - 1
        raise OTPError("Wrong code. %d attempt%s left." % (left, "" if left == 1 else "s"))
    execute("UPDATE otp_codes SET consumed = 1 WHERE id = ?", (row["id"],))
    return True


# ---------------------------------------------------------------- delivery

def _deliver(phone, code, channel):
    cfg = current_app.config
    provider = cfg["OTP_PROVIDER"]
    if channel == "whatsapp" and cfg.get("WHATSAPP_TOKEN") and cfg.get("WHATSAPP_PHONE_NUMBER_ID"):
        provider = "whatsapp"
    elif channel == "sms" and cfg.get("PLIVO_AUTH_ID") and cfg.get("PLIVO_AUTH_TOKEN"):
        provider = "plivo"
    elif channel == "sms" and cfg.get("TWILIO_ACCOUNT_SID") and cfg.get("TWILIO_AUTH_TOKEN"):
        provider = "twilio"

    if provider == "whatsapp":
        _send_whatsapp(phone, code)
    elif provider == "plivo":
        _send_plivo(phone, code)
    elif provider == "twilio":
        _send_twilio(phone, code)
    else:
        log.warning("[OTP console] %s via %s -> %s", phone, channel, code)
        print("\n  >>> OTP for %s (%s): %s\n" % (phone, channel, code), flush=True)


def _post(url, data, headers):
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        log.error("OTP provider error %s: %s", e.code, e.read()[:500])
        raise OTPError("We couldn't send the code right now. Try the other channel or retry shortly.")
    except urllib.error.URLError as e:
        log.error("OTP provider unreachable: %s", e)
        raise OTPError("We couldn't send the code right now. Please retry shortly.")


def _send_whatsapp(phone, code):
    """Meta WhatsApp Cloud API with an AUTHENTICATION category template that has
    a one-time-password 'copy code' button. Create the template in WhatsApp
    Manager and set WHATSAPP_TEMPLATE / WHATSAPP_TEMPLATE_LANG."""
    cfg = current_app.config
    url = "https://graph.facebook.com/%s/%s/messages" % (cfg["WHATSAPP_API_VERSION"], cfg["WHATSAPP_PHONE_NUMBER_ID"])
    payload = {
        "messaging_product": "whatsapp",
        "to": phone.lstrip("+"),
        "type": "template",
        "template": {
            "name": cfg["WHATSAPP_TEMPLATE"],
            "language": {"code": cfg["WHATSAPP_TEMPLATE_LANG"]},
            "components": [
                {"type": "body", "parameters": [{"type": "text", "text": code}]},
                {"type": "button", "sub_type": "url", "index": "0",
                 "parameters": [{"type": "text", "text": code}]},
            ],
        },
    }
    _post(url, json.dumps(payload).encode(), {
        "Authorization": "Bearer %s" % cfg["WHATSAPP_TOKEN"],
        "Content-Type": "application/json",
    })


def _send_twilio(phone, code):
    cfg = current_app.config
    sid = cfg["TWILIO_ACCOUNT_SID"]
    url = "https://api.twilio.com/2010-04-01/Accounts/%s/Messages.json" % sid
    body = "%s is your CarryBird verification code. It expires in %d minutes. Do not share it." % (code, OTP_TTL_MINUTES)
    data = urllib.parse.urlencode({"To": phone, "From": cfg["TWILIO_FROM"], "Body": body}).encode()
    auth = base64.b64encode(("%s:%s" % (sid, cfg["TWILIO_AUTH_TOKEN"])).encode()).decode()
    _post(url, data, {"Authorization": "Basic %s" % auth,
                      "Content-Type": "application/x-www-form-urlencoded"})


def _send_plivo(phone, code):
    """Plivo Message API: POST /v1/Account/{auth_id}/Message/ with basic auth.
    PLIVO_SRC is the sender: a Plivo number you own, or an alphanumeric sender ID
    where the destination country allows it."""
    cfg = current_app.config
    auth_id = cfg["PLIVO_AUTH_ID"]
    url = "https://api.plivo.com/v1/Account/%s/Message/" % auth_id
    payload = {
        "src": re.sub(r"[^0-9A-Za-z]", "", cfg["PLIVO_SRC"] or ""),  # "+91 22 6987 4131" -> "912269874131"
        "dst": phone.lstrip("+"),
        "text": "%s is your CarryBird verification code. It expires in %d minutes. Do not share it."
                % (code, OTP_TTL_MINUTES),
    }
    auth = base64.b64encode(("%s:%s" % (auth_id, cfg["PLIVO_AUTH_TOKEN"])).encode()).decode()
    _post(url, json.dumps(payload).encode(), {"Authorization": "Basic %s" % auth,
                                              "Content-Type": "application/json"})
