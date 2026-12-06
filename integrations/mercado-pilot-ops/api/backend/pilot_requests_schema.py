"""Additive schema for simulated customer requests."""

REQUESTS_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_bank_methods (
        id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES pilot_users(id),
        label TEXT NOT NULL, last_four TEXT NOT NULL, is_default INTEGER NOT NULL DEFAULT 0,
        created INTEGER NOT NULL, deleted INTEGER, CHECK (is_default IN (0,1))
    )""",
    """CREATE UNIQUE INDEX IF NOT EXISTS pilot_bank_methods_default
       ON pilot_bank_methods(user_id) WHERE deleted IS NULL AND is_default=1""",
    """CREATE TABLE IF NOT EXISTS pilot_funds_pins (
        user_id INTEGER PRIMARY KEY REFERENCES pilot_users(id), digest TEXT NOT NULL, updated INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_customer_requests (
        id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES pilot_users(id),
        kind TEXT NOT NULL CHECK (kind IN ('deposit','withdrawal','identity','margin')),
        status TEXT NOT NULL CHECK (status IN ('pending','needs_info','approved','rejected','cancelled')),
        currency TEXT CHECK (currency IN ('USD','MXN','RON')), amount INTEGER CHECK (amount > 0),
        submitted TEXT NOT NULL, details TEXT NOT NULL, reason TEXT,
        created INTEGER NOT NULL, updated INTEGER NOT NULL
    )""",
    """CREATE INDEX IF NOT EXISTS pilot_customer_requests_owner
       ON pilot_customer_requests(user_id,kind,status,currency)""",
    """CREATE INDEX IF NOT EXISTS pilot_customer_requests_queue
       ON pilot_customer_requests(status,kind,created DESC,id DESC)""",
    """CREATE UNIQUE INDEX IF NOT EXISTS pilot_customer_identity_pending
       ON pilot_customer_requests(user_id) WHERE kind='identity' AND status IN ('pending','needs_info')""",
    """CREATE TABLE IF NOT EXISTS pilot_request_events (
        id INTEGER PRIMARY KEY, request_id TEXT NOT NULL REFERENCES pilot_customer_requests(id),
        action TEXT NOT NULL, actor INTEGER NOT NULL REFERENCES pilot_users(id), reason TEXT,
        created INTEGER NOT NULL, cash_delta INTEGER NOT NULL DEFAULT 0, hold_delta INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE INDEX IF NOT EXISTS pilot_request_events_request
       ON pilot_request_events(request_id,id)""",
)
