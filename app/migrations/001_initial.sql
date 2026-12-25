PRAGMA user_version = 1;

CREATE TABLE IF NOT EXISTS shifts (
    id INTEGER PRIMARY KEY,
    work_date TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('shift', 'daily_total')),
    started_at TEXT,
    ended_at TEXT,
    app_trip_count INTEGER,
    satisfied_count INTEGER,
    dissatisfied_count INTEGER,
    personal_toll INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    fare INTEGER,
    app_total INTEGER,
    tip INTEGER,
    extra_fee INTEGER,
    passenger_toll INTEGER
);

CREATE INDEX IF NOT EXISTS shifts_work_date_idx ON shifts (work_date);

CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY,
    shift_id INTEGER NOT NULL REFERENCES shifts (id) ON DELETE CASCADE,
    pickup_area TEXT NOT NULL,
    dropoff_area TEXT NOT NULL,
    pickup_at TEXT,
    dropoff_at TEXT,
    fare INTEGER,
    app_total INTEGER,
    tip INTEGER,
    extra_fee INTEGER
);

CREATE INDEX IF NOT EXISTS trips_shift_idx ON trips (shift_id);

CREATE TABLE IF NOT EXISTS passenger_tolls (
    id INTEGER PRIMARY KEY,
    trip_id INTEGER NOT NULL REFERENCES trips (id) ON DELETE CASCADE,
    road TEXT,
    amount INTEGER
);

CREATE INDEX IF NOT EXISTS passenger_tolls_trip_idx ON passenger_tolls (trip_id);

CREATE TABLE IF NOT EXISTS create_requests (
    route TEXT NOT NULL,
    request_key TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    record_id INTEGER NOT NULL,
    PRIMARY KEY (route, request_key)
);
