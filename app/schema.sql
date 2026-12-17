CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,               -- verified (email code or Google)
    google_sub TEXT UNIQUE,                   -- Google account id, if they used Google sign-in
    name TEXT,
    phone TEXT,                               -- optional, NOT verified; shared only after a booking is accepted
    city TEXT,
    is_admin INTEGER NOT NULL DEFAULT 0,
    is_blocked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS login_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    consumed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_login_codes_email ON login_codes(email, created_at);

-- A traveller's listed journey. Only 'verified' trips are visible to senders.
CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    from_code TEXT NOT NULL,
    to_code TEXT NOT NULL,
    depart_date TEXT NOT NULL,
    airline TEXT,
    flight_no TEXT,
    pnr TEXT,
    capacity_kg REAL NOT NULL,
    categories TEXT NOT NULL,
    price_per_kg INTEGER,
    notes TEXT,
    ticket_path TEXT NOT NULL,
    ticket_name TEXT,
    status TEXT NOT NULL DEFAULT 'pending',      -- pending | verified | rejected | cancelled
    review_note TEXT,
    reviewed_by INTEGER REFERENCES users(id),
    reviewed_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_trips_route ON trips(from_code, to_code, depart_date, status);

-- Something a sender wants delivered.
CREATE TABLE IF NOT EXISTS parcels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    from_code TEXT NOT NULL,
    to_code TEXT NOT NULL,
    needed_by TEXT,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    weight_kg REAL NOT NULL,
    declared_value INTEGER,
    reward INTEGER,
    status TEXT NOT NULL DEFAULT 'open',         -- open | matched | closed
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_parcels_route ON parcels(from_code, to_code, status);

-- A match between one parcel and one trip.
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id),
    parcel_id INTEGER NOT NULL REFERENCES parcels(id),
    sender_id INTEGER NOT NULL REFERENCES users(id),
    traveler_id INTEGER NOT NULL REFERENCES users(id),
    initiated_by TEXT NOT NULL,                  -- sender | traveler
    status TEXT NOT NULL DEFAULT 'requested',    -- requested | accepted | declined | cancelled | picked_up | delivered
    price INTEGER,
    handover_code TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_bookings_users ON bookings(sender_id, traveler_id);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER NOT NULL REFERENCES bookings(id),
    user_id INTEGER REFERENCES users(id),        -- NULL = system event
    body TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER NOT NULL REFERENCES bookings(id),
    reviewer_id INTEGER NOT NULL REFERENCES users(id),
    reviewee_id INTEGER NOT NULL REFERENCES users(id),
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (booking_id, reviewer_id)
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reporter_id INTEGER NOT NULL REFERENCES users(id),
    booking_id INTEGER REFERENCES bookings(id),
    reported_user_id INTEGER REFERENCES users(id),
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',         -- open | resolved
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Uploaded files (ticket scans) stored in the database so they survive restarts on hosts without a disk.
CREATE TABLE IF NOT EXISTS uploads (
    key TEXT PRIMARY KEY,
    content_type TEXT NOT NULL,
    data BLOB NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
