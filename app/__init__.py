import os
import secrets
from datetime import date, datetime

from flask import Flask, abort, g, request, session

from . import db
from .constants import AIRPORTS, CATEGORIES, PROHIBITED, airport_label, city


def _env_bool(name, default=False):
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


def _load_dotenv(path):
    """Minimal .env loader so we don't need python-dotenv."""
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def create_app(test_config=None):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _load_dotenv(os.path.join(root, ".env"))

    app = Flask(__name__, instance_path=os.path.join(root, "instance"))
    debug = _env_bool("FLASK_DEBUG")
    secret = os.environ.get("SECRET_KEY")
    if not secret:
        if not debug and not (test_config or {}).get("TESTING"):
            raise RuntimeError("Set SECRET_KEY (see .env.example) before running in production.")
        secret = "dev-insecure-secret"

    app.config.update(
        SECRET_KEY=secret,
        DATABASE=os.environ.get("DATABASE_PATH", os.path.join(app.instance_path, "carrybird.sqlite")),
        UPLOAD_DIR=os.environ.get("UPLOAD_DIR", os.path.join(app.instance_path, "uploads")),
        MAX_CONTENT_LENGTH=8 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=_env_bool("SESSION_COOKIE_SECURE", not debug),
        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30,
        DEFAULT_COUNTRY_CODE=os.environ.get("DEFAULT_COUNTRY_CODE", "91"),
        CURRENCY=os.environ.get("CURRENCY", "₹"),
        ADMIN_PHONES={p.strip() for p in os.environ.get("ADMIN_PHONES", "").split(",") if p.strip()},
        OTP_PROVIDER=os.environ.get("OTP_PROVIDER", "console"),
        DEV_SHOW_OTP=_env_bool("DEV_SHOW_OTP", debug),
        WHATSAPP_TOKEN=os.environ.get("WHATSAPP_TOKEN"),
        WHATSAPP_PHONE_NUMBER_ID=os.environ.get("WHATSAPP_PHONE_NUMBER_ID"),
        WHATSAPP_TEMPLATE=os.environ.get("WHATSAPP_TEMPLATE", "carrybird_otp"),
        WHATSAPP_TEMPLATE_LANG=os.environ.get("WHATSAPP_TEMPLATE_LANG", "en"),
        WHATSAPP_API_VERSION=os.environ.get("WHATSAPP_API_VERSION", "v21.0"),
        PLIVO_AUTH_ID=os.environ.get("PLIVO_AUTH_ID"),
        PLIVO_AUTH_TOKEN=os.environ.get("PLIVO_AUTH_TOKEN"),
        PLIVO_SRC=os.environ.get("PLIVO_SRC"),
        TWILIO_ACCOUNT_SID=os.environ.get("TWILIO_ACCOUNT_SID"),
        TWILIO_AUTH_TOKEN=os.environ.get("TWILIO_AUTH_TOKEN"),
        TWILIO_FROM=os.environ.get("TWILIO_FROM"),
    )
    if test_config:
        app.config.update(test_config)

    if _env_bool("TRUST_PROXY"):
        # Behind Render/Railway's HTTPS proxy: trust one hop for scheme/host/client IP.
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    os.makedirs(app.config["UPLOAD_DIR"], exist_ok=True)
    db.init_app(app)
    from . import demo
    demo.init_app(app)

    # ------------------------------------------------------------ request hooks
    @app.before_request
    def load_user_and_check_csrf():
        g.user = None
        uid = session.get("uid")
        if uid:
            u = db.query("SELECT * FROM users WHERE id = ?", (uid,), one=True)
            if u and not u["is_blocked"]:
                g.user = u
            else:
                session.clear()
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        if request.method == "POST" and not app.config.get("WTF_CSRF_DISABLED"):
            token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
            if not token or not secrets.compare_digest(token, session["csrf"]):
                abort(400, "Your session expired. Go back, refresh the page and try again.")

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    # ------------------------------------------------------------ templates
    @app.context_processor
    def inject():
        return {
            "csrf_token": session.get("csrf", ""),
            "AIRPORTS": AIRPORTS,
            "CATEGORIES": CATEGORIES,
            "PROHIBITED": PROHIBITED,
            "CUR": app.config["CURRENCY"],
            "today": date.today().isoformat(),
            # Offer WhatsApp only when it can actually be delivered (or in console/dev mode).
            "wa_enabled": bool(app.config.get("WHATSAPP_TOKEN") and app.config.get("WHATSAPP_PHONE_NUMBER_ID"))
                          or app.config["OTP_PROVIDER"] == "console",
        }

    app.jinja_env.filters["airport"] = airport_label
    app.jinja_env.filters["city"] = city
    app.jinja_env.filters["cat"] = lambda c: CATEGORIES.get(c, c)

    def nice_date(s):
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").strftime("%a, %d %b %Y")
        except (TypeError, ValueError):
            return s or ""

    def first_name(n):
        return (n or "Member").split()[0]

    def money(v):
        return "" if v in (None, "") else "%s%s" % (app.config["CURRENCY"], format(int(v), ","))

    app.jinja_env.filters["nice_date"] = nice_date
    app.jinja_env.filters["first_name"] = first_name
    app.jinja_env.filters["money"] = money

    # ------------------------------------------------------------ blueprints
    from . import admin, auth, bookings, main, parcels, trips
    for bp in (auth.bp, main.bp, trips.bp, parcels.bp, bookings.bp, admin.bp):
        app.register_blueprint(bp)

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def handle_error(e):
        from flask import render_template
        code = getattr(e, "code", 500)
        msg = {413: "That file is too large (max 8 MB)."}.get(code, getattr(e, "description", "Something went wrong."))
        return render_template("error.html", code=code, message=msg), code

    return app
