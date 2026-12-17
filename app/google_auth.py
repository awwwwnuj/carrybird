"""'Continue with Google' via OAuth 2.0 / OpenID Connect, using only the standard library.

Setup: Google Cloud Console -> APIs & Services -> Credentials -> Create OAuth client ID
(type: Web application). Add Authorized redirect URI(s):
    http://127.0.0.1:5000/auth/google/callback          (local)
    https://<your-app>.onrender.com/auth/google/callback (production)
Then set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET.
"""
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request

from flask import current_app, session, url_for

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


class GoogleAuthError(Exception):
    pass


def enabled():
    cfg = current_app.config
    return bool(cfg.get("GOOGLE_CLIENT_ID") and cfg.get("GOOGLE_CLIENT_SECRET"))


def _redirect_uri():
    return url_for("auth.google_callback", _external=True)


def authorization_url(next_url=None):
    state = secrets.token_urlsafe(24)
    session["google_state"] = state
    session["google_next"] = next_url
    params = {
        "client_id": current_app.config["GOOGLE_CLIENT_ID"],
        "redirect_uri": _redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    }
    return AUTH_URL + "?" + urllib.parse.urlencode(params)


def fetch_user(code, state):
    """Exchange the auth code and return {'sub','email','name'} for a verified Google email."""
    expected = session.pop("google_state", None)
    if not expected or not state or not secrets.compare_digest(expected, state):
        raise GoogleAuthError("Sign-in expired. Please try again.")
    data = urllib.parse.urlencode({
        "code": code,
        "client_id": current_app.config["GOOGLE_CLIENT_ID"],
        "client_secret": current_app.config["GOOGLE_CLIENT_SECRET"],
        "redirect_uri": _redirect_uri(),
        "grant_type": "authorization_code",
    }).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=data), timeout=10) as r:
            token = json.load(r)
        req = urllib.request.Request(USERINFO_URL, headers={"Authorization": "Bearer " + token["access_token"]})
        with urllib.request.urlopen(req, timeout=10) as r:
            info = json.load(r)
    except (urllib.error.URLError, KeyError, ValueError) as e:
        current_app.logger.error("Google sign-in failed: %r", e)
        raise GoogleAuthError("Google sign-in failed. Please try again.")
    if not info.get("email") or not info.get("email_verified"):
        raise GoogleAuthError("Your Google account's email isn't verified.")
    return {"sub": info["sub"], "email": info["email"].lower(), "name": info.get("name") or ""}
