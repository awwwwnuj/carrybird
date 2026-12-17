import functools
import os
import re
import secrets

from flask import abort, current_app, g, redirect, request, url_for

from .constants import AIRPORTS
from .db import execute, query

ALLOWED_TICKET_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


def login_required(view):
    @functools.wraps(view)
    def wrapped(*a, **kw):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.full_path))
        if not g.user["name"] and request.endpoint not in ("auth.onboarding", "auth.logout"):
            return redirect(url_for("auth.onboarding", next=request.full_path))
        return view(*a, **kw)
    return wrapped


def admin_required(view):
    @functools.wraps(view)
    @login_required
    def wrapped(*a, **kw):
        if not g.user["is_admin"]:
            abort(403)
        return view(*a, **kw)
    return wrapped


def normalize_phone(raw):
    """Return E.164 (+<country><number>) or None."""
    s = re.sub(r"[\s\-().]", "", raw or "")
    if s.startswith("00"):
        s = "+" + s[2:]
    if not s.startswith("+"):
        s = s.lstrip("0")
        if len(s) == 10:
            s = "+" + current_app.config.get("DEFAULT_COUNTRY_CODE", "91") + s
        else:
            s = "+" + s
    return s if re.fullmatch(r"\+[1-9]\d{7,14}", s) else None


def normalize_email(raw):
    """Lower-cased email if it looks valid, else None."""
    e = (raw or "").strip().lower()
    if len(e) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", e):
        return None
    return e


def mask_email(e):
    """a••••@gmail.com"""
    if not e or "@" not in e:
        return e
    local, domain = e.split("@", 1)
    return local[:1] + "••••" + "@" + domain


def airport_code(raw):
    """Accept 'DEL', 'del', or 'Delhi (DEL)' and return a known IATA code or None."""
    raw = (raw or "").strip().upper()
    m = re.search(r"\(([A-Z]{3})\)\s*$", raw)
    code = m.group(1) if m else raw
    return code if code in AIRPORTS else None


def safe_next(target):
    """Only allow local redirects."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return None


def save_upload(file_storage, prefix):
    name = file_storage.filename or ""
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_TICKET_EXT:
        return None, "Upload a PDF or an image (PNG, JPG, WEBP)."
    head = file_storage.stream.read(16)
    file_storage.stream.seek(0)
    looks_ok = (
        head.startswith(b"%PDF") or head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8")
        or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")
    )
    if not looks_ok:
        return None, "That file doesn't look like a valid PDF or image."
    stored = "%s_%s%s" % (prefix, secrets.token_hex(12), ext)
    data = file_storage.stream.read()
    content_type = {".pdf": "application/pdf", ".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
    execute("INSERT INTO uploads (key, content_type, data) VALUES (?, ?, ?)", (stored, content_type, data))
    return stored, None


def to_float(v, lo=None, hi=None):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if (lo is not None and f < lo) or (hi is not None and f > hi):
        return None
    return round(f, 1)


def to_int(v, lo=0, hi=10 ** 9):
    if v in (None, ""):
        return None
    try:
        i = int(float(v))
    except (TypeError, ValueError):
        return None
    return i if lo <= i <= hi else None


def user_rating(user_id):
    r = query("SELECT ROUND(AVG(rating), 1) AS avg, COUNT(*) AS n FROM reviews WHERE reviewee_id = ?",
              (user_id,), one=True)
    return {"avg": r["avg"], "n": r["n"]}


def completed_count(user_id):
    r = query("SELECT COUNT(*) AS n FROM bookings WHERE status = 'delivered' AND (sender_id = ? OR traveler_id = ?)",
              (user_id, user_id), one=True)
    return r["n"]
