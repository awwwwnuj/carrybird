# CarryBird 🐦

Peer-to-peer delivery by air. Travellers list their flights and earn from spare luggage space. Senders find ticket-verified travellers on their route to carry documents, passports, electronics and other small items.

## What's in v1

- **Sign in with Google or an email code.** No passwords and no SMS costs.
- **Traveller flow:** list a trip (route, date, spare kg, accepted item types, price per kg), then upload the ticket. The trip stays hidden until a human verifier approves it.
- **Sender flow:** search verified trips by route, date and item type, then request a traveller with item details. Senders can also post an item so travellers on that route can offer to carry it.
- **Bookings:** requested → accepted → picked up → delivered. Contact details (email, plus phone if given) are shared only after acceptance. The traveller confirms they inspected the item at pickup. The recipient's 4-digit handover code is required to mark it delivered. Capacity is checked on every request and accept.
- **In-booking chat**, ratings after delivery, and "report a problem".
- **Back office** at `/admin`: a ticket-verification queue with a side-by-side ticket viewer, a checklist, and approve or reject with a reason. Also user search with block/unblock (blocking takes down listings) and a reports queue.
- **Safety:** prohibited-items list, declarations on both sides, CSRF on every form, private ticket files, uploads checked by file signature, session rotated at login.

Stack: Python 3.9+, Flask, SQLite and Jinja templates. Flask is the only dependency (gunicorn is also listed for production).

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env          # set SECRET_KEY, and put your email in ADMIN_EMAILS
.venv/bin/flask --app wsgi seed-demo   # optional sample data
.venv/bin/flask --app wsgi run --debug
```

Open http://127.0.0.1:5000. With `EMAIL_PROVIDER=console`, the sign-in code is printed in the terminal and, in dev, shown on screen. Sign in with an email listed in `ADMIN_EMAILS` to get the **Admin** link.

Tests (all flows end-to-end): `.venv/bin/python -m unittest discover -s tests -v`

## Sign-in (free)

No passwords and no SMS. There are two options, and both lead to the same account for the same email:

1. **Continue with Google**: free, and nothing needs to be sent. In Google Cloud Console, go to *APIs & Services → Credentials → Create OAuth client ID* and choose *Web application*. Add these redirect URIs:
   - `http://127.0.0.1:5000/auth/google/callback`
   - `https://<your-app>.onrender.com/auth/google/callback`

   Then set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. The button only appears when both are set.
2. **Code by email**: a 6-digit code that lasts 10 minutes, with 5 tries, a 30 s resend cooldown and 5 codes an hour. With `EMAIL_PROVIDER=console`, the code is printed in the terminal. For real email, set `EMAIL_PROVIDER=smtp`. With Gmail, turn on 2-Step Verification, create an [App Password](https://myaccount.google.com/apppasswords), and use it as `SMTP_PASSWORD` with `SMTP_USER=you@gmail.com`.

Admins (ticket verifiers) are the emails listed in `ADMIN_EMAILS`. Phone numbers are optional and unverified. Users can add one for WhatsApp, and it is shown only after a booking is accepted.

## Deploy

Any host with Python and a persistent disk works (Render, Railway, Fly.io, a VM):

```bash
SECRET_KEY=... ADMIN_EMAILS=you@gmail.com GOOGLE_CLIENT_ID=... GOOGLE_CLIENT_SECRET=... TRUST_PROXY=1 \
DATABASE_PATH=/data/carrybird.sqlite UPLOAD_DIR=/data/uploads \
gunicorn -w 2 -b 0.0.0.0:8000 wsgi:app
```

Serve it over HTTPS. Secure cookies are on by default when `FLASK_DEBUG` is off. Back up `/data`, because it holds the DB and the tickets.

## Next steps (not in v1)

- OCR or AI pre-check of tickets (passenger name, route, date, PNR) to auto-fill the verifier's checklist
- Payments and escrow (e.g. Razorpay), released on handover-code confirmation
- Email notifications for requests, accepts and messages
- Government ID / KYC for travellers carrying high-value items
- Postgres and object storage (S3) for uploads once traffic grows; per-IP rate limiting
