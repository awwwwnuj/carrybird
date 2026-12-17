# CarryBird 🐦

Peer-to-peer delivery by air. Travellers list their flights and earn from spare luggage space. Senders find ticket-verified travellers on their route to carry documents, passports, electronics and other small items.

## What's in v1

- **Phone login with OTP** sent over WhatsApp or SMS (6-digit code, 5-minute expiry, 5 tries, 30 s resend cooldown, 5 codes an hour). No passwords.
- **Traveller flow:** list a trip (route, date, spare kg, accepted item types, price per kg), then upload the ticket. The trip stays hidden until a human verifier approves it.
- **Sender flow:** search verified trips by route, date and item type, then request a traveller with item details. Senders can also post an item so travellers on that route can offer to carry it.
- **Bookings:** requested → accepted → picked up → delivered. Phone numbers are shared only after acceptance. The traveller confirms they inspected the item at pickup. The recipient's 4-digit handover code is required to mark it delivered. Capacity is checked on every request and accept.
- **In-booking chat**, ratings after delivery, and "report a problem".
- **Back office** at `/admin`: a ticket-verification queue with a side-by-side ticket viewer, a checklist, and approve or reject with a reason. Also user search with block/unblock (blocking takes down listings) and a reports queue.
- **Safety:** prohibited-items list, declarations on both sides, CSRF on every form, private ticket files, uploads checked by file signature, session rotated at login.

Stack: Python 3.9+, Flask, SQLite and Jinja templates. Flask is the only dependency (gunicorn is also listed for production).

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env          # set SECRET_KEY, and put your number in ADMIN_PHONES
.venv/bin/flask --app wsgi seed-demo   # optional sample data
.venv/bin/flask --app wsgi run --debug
```

Open http://127.0.0.1:5000. With `OTP_PROVIDER=console`, the code is printed in the terminal and, in dev, shown on screen. Log in with a number listed in `ADMIN_PHONES` to get the **Admin** link.

Tests (all flows end-to-end): `.venv/bin/python -m unittest discover -s tests -v`

## OTP delivery: what's free?

Neither channel is truly free at scale:

| Option | Notes |
|---|---|
| **WhatsApp Cloud API** (Meta, direct) | No platform fee. Meta charges per *authentication* template message. In India this is usually cheaper than SMS and needs no DLT registration. Requires a Meta Business account, a phone number and an approved AUTHENTICATION template with a copy-code button. Set `WHATSAPP_*`. |
| **SMS via Plivo** (wired in) | Paid per SMS from your Plivo credits. Plivo now sends to Indian numbers over international (ILDO) routes from about US$0.08 per SMS, so no DLT registration is needed. Set `OTP_PROVIDER=plivo` and `PLIVO_AUTH_ID`, `PLIVO_AUTH_TOKEN`, `PLIVO_SRC`. Plivo's managed *Verify* product needs a monthly minimum, so the app makes and checks codes itself and uses Plivo only to deliver them. |
| **SMS via Twilio** | Paid per SMS. For Indian numbers you need DLT sender/template registration. Set `TWILIO_*`. |
| **Firebase Phone Auth** | Has a small free daily quota, but it runs in the browser and would need a different integration. Not wired in. |

Recommended for v1: use WhatsApp as the primary channel and SMS as the fallback. The login page lets the user pick. If a channel's credentials are missing, the app falls back to `OTP_PROVIDER`. When WhatsApp isn't configured, the login page offers SMS only. Check current Meta and Twilio pricing before launch.

## Deploy

Any host with Python and a persistent disk works (Render, Railway, Fly.io, a VM):

```bash
SECRET_KEY=... ADMIN_PHONES=+91... OTP_PROVIDER=whatsapp WHATSAPP_TOKEN=... WHATSAPP_PHONE_NUMBER_ID=... \
DATABASE_PATH=/data/carrybird.sqlite UPLOAD_DIR=/data/uploads \
gunicorn -w 2 -b 0.0.0.0:8000 wsgi:app
```

Serve it over HTTPS. Secure cookies are on by default when `FLASK_DEBUG` is off. Back up `/data`, because it holds the DB and the tickets.

## Next steps (not in v1)

- OCR or AI pre-check of tickets (passenger name, route, date, PNR) to auto-fill the verifier's checklist
- Payments and escrow (e.g. Razorpay), released on handover-code confirmation
- WhatsApp notifications for requests, accepts and messages
- Government ID / KYC for travellers carrying high-value items
- Postgres and object storage (S3) for uploads once traffic grows; per-IP rate limiting
