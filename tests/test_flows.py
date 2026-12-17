"""End-to-end flow tests. Run: .venv/bin/python -m unittest discover -s tests -v"""
import io
import os
import re
import shutil
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

from app import create_app
from app import otp as otp_mod

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
FUTURE = (date.today() + timedelta(days=10)).isoformat()


# Set TEST_DATABASE_URL=postgresql://... to run the same tests against Postgres (e.g. Supabase).
# Each test uses its own throwaway schema, dropped afterwards, so real tables are never touched.
PG_URL = os.environ.get("TEST_DATABASE_URL")


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        cfg = {
            "TESTING": True, "SECRET_KEY": "test",
            "DATABASE": os.path.join(self.tmp, "t.sqlite"), "DATABASE_URL": None,
            "ADMIN_EMAILS": {"u9000000000@example.com"},
            "SESSION_COOKIE_SECURE": False,
        }
        if PG_URL:
            import secrets as _s
            import psycopg
            schema = "carrybird_test_" + _s.token_hex(4)
            with psycopg.connect(PG_URL, autocommit=True, prepare_threshold=None) as con:
                con.execute("CREATE SCHEMA " + schema)

            def drop():
                with psycopg.connect(PG_URL, autocommit=True, prepare_threshold=None) as con:
                    con.execute("DROP SCHEMA %s CASCADE" % schema)
            self.addCleanup(drop)
            cfg.update(DATABASE_URL=PG_URL, DATABASE_SCHEMA=schema)
        self.app = create_app(cfg)
        self.codes = {}
        patcher = mock.patch.object(otp_mod, "_deliver", side_effect=lambda e, c: self.codes.__setitem__(e, c))
        patcher.start()
        self.addCleanup(patcher.stop)

    # helpers ---------------------------------------------------------------
    def csrf(self, c):
        with c.session_transaction() as s:
            return s.get("csrf") or ""

    def post(self, c, url, data=None, **kw):
        c.get("/")  # ensure csrf token exists
        data = dict(data or {})
        data["csrf_token"] = self.csrf(c)
        return c.post(url, data=data, **kw)

    def login(self, uid, name, phone=""):
        """Sign in by email code as u<uid>@example.com and finish onboarding."""
        c = self.app.test_client()
        email = "u%s@example.com" % uid
        r = self.post(c, "/login", {"email": email.upper()})  # case-insensitive
        self.assertEqual(r.status_code, 302, r.data[:500])
        r = self.post(c, "/verify", {"code": self.codes[email]})
        self.assertIn("/welcome", r.headers["Location"])
        r = self.post(c, "/welcome", {"name": name, "phone": phone, "agree": "1"})
        self.assertEqual(r.status_code, 302)
        return c

    def status(self, bid):
        from app.db import query
        with self.app.app_context():
            return query("SELECT status FROM bookings WHERE id = ?", (bid,), one=True)["status"]

    def booking_id(self, resp):
        return int(re.search(r"/bookings/(\d+)", resp.headers["Location"]).group(1))

    # tests -----------------------------------------------------------------
    def test_csrf_required(self):
        c = self.app.test_client()
        c.get("/")
        self.assertEqual(c.post("/login", data={"email": "a@example.com"}).status_code, 400)

    def test_wrong_otp_and_lockout(self):
        c = self.app.test_client()
        self.post(c, "/login", {"email": "a@example.com"})
        for _ in range(5):
            r = self.post(c, "/verify", {"code": "000000" if self.codes["a@example.com"] != "000000" else "111111"})
            self.assertEqual(r.status_code, 400)
        r = self.post(c, "/verify", {"code": self.codes["a@example.com"]})
        self.assertIn(b"Too many wrong attempts", r.data)

    def test_resend_cooldown(self):
        c = self.app.test_client()
        self.post(c, "/login", {"email": "a@example.com"})
        r = self.post(c, "/login", {"email": "a@example.com"})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(self.post(c, "/login", {"email": "not-an-email"}).status_code, 400)

    def test_full_marketplace_flow(self):
        traveler = self.login("9811111111", "Asha Traveller", phone="98111 11111")
        sender = self.login("9822222222", "Ravi Sender")
        admin = self.login("9000000000", "Ops Admin")

        # Traveller lists a trip with a ticket
        r = self.post(traveler, "/trips/new", {
            "from": "Delhi (DEL)", "to": "DXB", "depart_date": FUTURE, "airline": "Emirates",
            "flight_no": "ek 511", "capacity_kg": "5", "categories": ["documents", "electronics"],
            "price_per_kg": "800", "declare": "1", "ticket": (io.BytesIO(PDF), "eticket.pdf"),
        }, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302, r.data[:800])
        trip_url = r.headers["Location"]
        trip_id = int(trip_url.rsplit("/", 1)[1])

        # Not public until verified
        self.assertEqual(self.app.test_client().get(trip_url).status_code, 404)
        self.assertNotIn(b"Emirates", self.app.test_client().get("/search?from=DEL&to=DXB").data)
        # Ticket is private
        self.assertEqual(sender.get("/trips/%d/ticket" % trip_id).status_code, 404)
        self.assertEqual(admin.get("/trips/%d/ticket" % trip_id).status_code, 200)
        # Non-admin can't reach back office
        self.assertEqual(sender.get("/admin/").status_code, 403)

        # Admin approves
        self.assertIn(b"Asha Traveller", admin.get("/admin/").data)
        r = self.post(admin, "/admin/trips/%d" % trip_id, {"decision": "approve"})
        self.assertEqual(r.status_code, 302)
        self.assertIn(b"Emirates", self.app.test_client().get("/search?from=Delhi+%28DEL%29&to=DXB").data)

        # Sender requests with a new item: too heavy first
        r = self.post(sender, "/trips/%d/request" % trip_id, {
            "title": "Laptop", "category": "electronics", "weight_kg": "9", "declare": "1"})
        self.assertIn("#request", r.headers["Location"])
        r = self.post(sender, "/trips/%d/request" % trip_id, {
            "title": "Passport & visa papers", "category": "documents", "weight_kg": "0.3",
            "declared_value": "0", "message": "Urgent, thanks!", "declare": "1"})
        bid = self.booking_id(r)
        page = sender.get("/bookings/%d" % bid).data
        self.assertNotIn(b"u9811111111@example.com", page)  # traveller contact hidden pre-accept
        self.assertNotIn(b"+919811111111", page)
        self.assertEqual(self.app.test_client().get("/bookings/%d" % bid).status_code, 302)  # anon -> login
        # Sender can't accept their own request
        self.post(sender, "/bookings/%d/action" % bid, {"action": "accept"})
        self.assertEqual(self.status(bid), "requested")

        # Traveller accepts -> phones shared, sender sees handover code
        self.post(traveler, "/bookings/%d/action" % bid, {"action": "accept"})
        page = sender.get("/bookings/%d" % bid).data.decode()
        self.assertIn("u9811111111@example.com", page)
        self.assertIn("wa.me/919811111111", page)  # optional phone shared after accept
        code = re.search(r"Handover code</span><b>(\d{4})</b>", page).group(1)

        self.post(traveler, "/bookings/%d/message" % bid, {"body": "Meet at T3 at 6pm?"})
        self.assertIn(b"Meet at T3", sender.get("/bookings/%d" % bid).data)

        self.post(traveler, "/bookings/%d/action" % bid, {"action": "pickup"})
        r = self.post(traveler, "/bookings/%d/action" % bid, {"action": "deliver", "code": "0000" if code != "0000" else "1111"})
        self.assertEqual(self.status(bid), "picked_up")
        self.post(traveler, "/bookings/%d/action" % bid, {"action": "deliver", "code": code})
        self.assertEqual(self.status(bid), "delivered")

        self.post(sender, "/bookings/%d/review" % bid, {"rating": "5", "comment": "Superb"})
        self.assertIn(b"Superb", self.app.test_client().get("/u/1").data)

    def test_traveler_offers_on_posted_item(self):
        traveler = self.login("9811111111", "Asha Traveller")
        sender = self.login("9822222222", "Ravi Sender")
        admin = self.login("9000000000", "Ops Admin")
        r = self.post(sender, "/items/new", {"from": "BOM", "to": "Singapore (SIN)", "title": "Camera lens",
                                             "category": "electronics", "weight_kg": "1.2", "reward": "1500", "declare": "1"})
        self.assertEqual(r.status_code, 302, r.data[:500])
        pid = int(r.headers["Location"].rsplit("/", 1)[1])
        self.assertIn(b"Camera lens", self.app.test_client().get("/items/?from=BOM").data)

        r = self.post(traveler, "/trips/new", {
            "from": "BOM", "to": "SIN", "depart_date": FUTURE, "capacity_kg": "3", "categories": ["electronics"],
            "declare": "1", "ticket": (io.BytesIO(PDF), "t.pdf")}, content_type="multipart/form-data")
        tid = int(r.headers["Location"].rsplit("/", 1)[1])
        # Can't offer with an unverified trip
        r = self.post(traveler, "/items/%d/offer" % pid, {"trip_id": tid})
        self.assertNotIn("/bookings/", r.headers["Location"])
        self.post(admin, "/admin/trips/%d" % tid, {"decision": "approve"})
        r = self.post(traveler, "/items/%d/offer" % pid, {"trip_id": tid, "message": "Can carry"})
        bid = self.booking_id(r)
        # Traveller can't accept their own offer; sender can
        self.post(traveler, "/bookings/%d/action" % bid, {"action": "accept"})
        self.assertEqual(self.status(bid), "requested")
        self.post(sender, "/bookings/%d/action" % bid, {"action": "accept"})
        self.assertEqual(self.status(bid), "accepted")
        # Cancelling an accepted booking needs a reason, then reopens the item
        self.post(sender, "/bookings/%d/action" % bid, {"action": "cancel"})
        self.assertEqual(self.status(bid), "accepted")
        self.post(sender, "/bookings/%d/action" % bid, {"action": "cancel", "reason": "Plans changed"})
        self.assertEqual(self.status(bid), "cancelled")
        self.assertIn(b"Camera lens", self.app.test_client().get("/items/").data)

    def test_reject_requires_reason_and_bad_upload(self):
        traveler = self.login("9811111111", "Asha Traveller")
        admin = self.login("9000000000", "Ops Admin")
        r = self.post(traveler, "/trips/new", {
            "from": "DEL", "to": "LHR", "depart_date": FUTURE, "capacity_kg": "2", "categories": ["documents"],
            "declare": "1", "ticket": (io.BytesIO(b"MZ not a pdf"), "evil.pdf")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        r = self.post(traveler, "/trips/new", {
            "from": "DEL", "to": "LHR", "depart_date": FUTURE, "capacity_kg": "2", "categories": ["documents"],
            "declare": "1", "ticket": (io.BytesIO(PDF), "t.pdf")}, content_type="multipart/form-data")
        tid = int(r.headers["Location"].rsplit("/", 1)[1])
        self.post(admin, "/admin/trips/%d" % tid, {"decision": "reject"})
        self.assertIn(b"Verification pending", traveler.get("/trips/%d" % tid).data)
        self.post(admin, "/admin/trips/%d" % tid, {"decision": "reject", "note": "Name doesn't match"})
        self.assertIn(b"Name doesn&#39;t match", traveler.get("/trips/%d" % tid).data)

    def test_smtp_email_sent(self):
        self.app.config.update(EMAIL_PROVIDER="smtp", SMTP_HOST="smtp.gmail.com", SMTP_PORT="587",
                               SMTP_USER="bot@gmail.com", SMTP_PASSWORD="app-pass", SMTP_FROM="CarryBird <bot@gmail.com>")
        server = mock.MagicMock()
        server.__enter__.return_value = server
        with self.app.test_request_context(), mock.patch.object(otp_mod.smtplib, "SMTP", return_value=server) as smtp:
            otp_mod._send_smtp("x@example.com", "123456")
        smtp.assert_called_once_with("smtp.gmail.com", 587, timeout=15)
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("bot@gmail.com", "app-pass")
        msg = server.send_message.call_args[0][0]
        self.assertEqual(msg["To"], "x@example.com")
        self.assertIn("123456", msg["Subject"])

    def test_google_sign_in(self):
        import json
        from app import google_auth
        self.app.config.update(GOOGLE_CLIENT_ID="cid", GOOGLE_CLIENT_SECRET="csecret")
        c = self.app.test_client()
        self.assertIn(b"Continue with Google", c.get("/login").data)
        r = c.get("/auth/google?next=/items/new")
        self.assertIn("accounts.google.com", r.headers["Location"])
        state = re.search(r"state=([^&]+)", r.headers["Location"]).group(1)

        class Resp:
            def __init__(self, d): self.d = d
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return json.dumps(self.d).encode()

        def fake_urlopen(req, timeout=None):
            if "token" in req.full_url:
                return Resp({"access_token": "at"})
            return Resp({"sub": "g-123", "email": "Asha@Gmail.com", "email_verified": True, "name": "Asha Rao"})

        # Wrong state is rejected
        with mock.patch.object(google_auth.urllib.request, "urlopen", fake_urlopen):
            r = c.get("/auth/google/callback?code=abc&state=forged")
        self.assertIn("/login", r.headers["Location"])
        r = c.get("/auth/google?next=/items/new")
        state = re.search(r"state=([^&]+)", r.headers["Location"]).group(1)
        with mock.patch.object(google_auth.urllib.request, "urlopen", fake_urlopen):
            r = c.get("/auth/google/callback?code=abc&state=" + state)
        self.assertIn("/welcome", r.headers["Location"])
        self.assertIn(b"Asha Rao", c.get(r.headers["Location"]).data)  # name prefilled from Google
        # Same email via code later -> same account
        c2 = self.app.test_client()
        self.post(c2, "/login", {"email": "asha@gmail.com"})
        self.post(c2, "/verify", {"code": self.codes["asha@gmail.com"]})
        with c.session_transaction() as s1, c2.session_transaction() as s2:
            self.assertEqual(s1["uid"], s2["uid"])

    def test_failed_delivery_does_not_block_retry(self):
        c = self.app.test_client()
        with mock.patch.object(otp_mod, "_deliver", side_effect=otp_mod.OTPError("provider down")):
            r = self.post(c, "/login", {"email": "a@example.com"})
            self.assertIn(b"provider down", r.data)
        r = self.post(c, "/login", {"email": "a@example.com"})  # immediate retry is allowed
        self.assertEqual(r.status_code, 302)

    def test_pages_render(self):
        c = self.login("9811111111", "Asha")
        for url in ("/", "/search", "/items/", "/how-it-works", "/dashboard", "/me", "/trips/new", "/items/new", "/nope"):
            r = c.get(url)
            self.assertIn(r.status_code, (200, 404), url)


if __name__ == "__main__":
    unittest.main()
