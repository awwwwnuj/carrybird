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


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.app = create_app({
            "TESTING": True, "SECRET_KEY": "test",
            "DATABASE": os.path.join(self.tmp, "t.sqlite"),
            "UPLOAD_DIR": os.path.join(self.tmp, "up"),
            "ADMIN_PHONES": {"+919000000000"},
            "SESSION_COOKIE_SECURE": False,
        })
        os.makedirs(self.app.config["UPLOAD_DIR"], exist_ok=True)
        self.codes = {}
        patcher = mock.patch.object(otp_mod, "_deliver", side_effect=lambda p, c, ch: self.codes.__setitem__(p, c))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.tmp)

    # helpers ---------------------------------------------------------------
    def csrf(self, c):
        with c.session_transaction() as s:
            return s.get("csrf") or ""

    def post(self, c, url, data=None, **kw):
        c.get("/")  # ensure csrf token exists
        data = dict(data or {})
        data["csrf_token"] = self.csrf(c)
        return c.post(url, data=data, **kw)

    def login(self, phone, name):
        c = self.app.test_client()
        r = self.post(c, "/login", {"phone": phone, "channel": "whatsapp"})
        self.assertEqual(r.status_code, 302, r.data[:500])
        e164 = "+91" + phone if not phone.startswith("+") else phone
        r = self.post(c, "/verify", {"code": self.codes[e164]})
        self.assertIn("/welcome", r.headers["Location"])
        r = self.post(c, "/welcome", {"name": name, "agree": "1"})
        self.assertEqual(r.status_code, 302)
        return c

    def status(self, bid):
        import sqlite3
        con = sqlite3.connect(self.app.config["DATABASE"])
        try:
            return con.execute("SELECT status FROM bookings WHERE id = ?", (bid,)).fetchone()[0]
        finally:
            con.close()

    def booking_id(self, resp):
        return int(re.search(r"/bookings/(\d+)", resp.headers["Location"]).group(1))

    # tests -----------------------------------------------------------------
    def test_csrf_required(self):
        c = self.app.test_client()
        c.get("/")
        self.assertEqual(c.post("/login", data={"phone": "9876543210"}).status_code, 400)

    def test_wrong_otp_and_lockout(self):
        c = self.app.test_client()
        self.post(c, "/login", {"phone": "9876543210"})
        for _ in range(5):
            r = self.post(c, "/verify", {"code": "000000" if self.codes["+919876543210"] != "000000" else "111111"})
            self.assertEqual(r.status_code, 400)
        r = self.post(c, "/verify", {"code": self.codes["+919876543210"]})
        self.assertIn(b"Too many wrong attempts", r.data)

    def test_resend_cooldown(self):
        c = self.app.test_client()
        self.post(c, "/login", {"phone": "9876543210"})
        r = self.post(c, "/login", {"phone": "9876543210"})
        self.assertEqual(r.status_code, 429)

    def test_full_marketplace_flow(self):
        traveler = self.login("9811111111", "Asha Traveller")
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
        self.assertNotIn(b"+919811111111", page)  # traveller phone hidden pre-accept
        self.assertEqual(self.app.test_client().get("/bookings/%d" % bid).status_code, 302)  # anon -> login
        # Sender can't accept their own request
        self.post(sender, "/bookings/%d/action" % bid, {"action": "accept"})
        self.assertEqual(self.status(bid), "requested")

        # Traveller accepts -> phones shared, sender sees handover code
        self.post(traveler, "/bookings/%d/action" % bid, {"action": "accept"})
        page = sender.get("/bookings/%d" % bid).data.decode()
        self.assertIn("+919811111111", page)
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

    def test_plivo_sms_request(self):
        import json
        self.app.config.update(PLIVO_AUTH_ID="MAXXXX", PLIVO_AUTH_TOKEN="tok", PLIVO_SRC="14155550123",
                               OTP_PROVIDER="plivo")
        sent = {}

        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"message": "message(s) queued"}'

        def fake_urlopen(req, timeout=None):
            sent.update(url=req.full_url, body=json.loads(req.data), auth=req.headers["Authorization"])
            return Resp()

        with self.app.test_request_context(), mock.patch.object(otp_mod.urllib.request, "urlopen", fake_urlopen):
            otp_mod._send_plivo("+919876543210", "123456")
        self.assertEqual(sent["url"], "https://api.plivo.com/v1/Account/MAXXXX/Message/")
        self.assertEqual(sent["body"]["dst"], "919876543210")
        self.assertEqual(sent["body"]["src"], "14155550123")
        self.assertIn("123456", sent["body"]["text"])
        self.assertTrue(sent["auth"].startswith("Basic "))
        # With WhatsApp unconfigured, login offers SMS only
        page = self.app.test_client().get("/login").data
        self.assertNotIn(b'value="whatsapp"', page)

    def test_failed_delivery_does_not_block_retry(self):
        c = self.app.test_client()
        with mock.patch.object(otp_mod, "_deliver", side_effect=otp_mod.OTPError("provider down")):
            r = self.post(c, "/login", {"phone": "9876543210"})
            self.assertIn(b"provider down", r.data)
        r = self.post(c, "/login", {"phone": "9876543210"})  # immediate retry is allowed
        self.assertEqual(r.status_code, 302)

    def test_pages_render(self):
        c = self.login("9811111111", "Asha")
        for url in ("/", "/search", "/items/", "/how-it-works", "/dashboard", "/me", "/trips/new", "/items/new", "/nope"):
            r = c.get(url)
            self.assertIn(r.status_code, (200, 404), url)


if __name__ == "__main__":
    unittest.main()
