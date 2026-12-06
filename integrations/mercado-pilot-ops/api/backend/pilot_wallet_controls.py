"""Per-customer, per-currency access to existing simulated quant wallets."""

from fastapi import HTTPException

from .market import MARKET_FOR

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_wallet_controls (
        user_id INTEGER NOT NULL REFERENCES pilot_users(id),
        currency TEXT NOT NULL CHECK(currency IN ('MXN','RON','USD')),
        status TEXT NOT NULL CHECK(status IN ('open','restricted','closed')),
        actor INTEGER NOT NULL REFERENCES pilot_users(id),
        updated INTEGER NOT NULL,
        PRIMARY KEY(user_id,currency)
    )""",
)
ACTIONS = {"open": "open", "pause": "restricted", "close": "closed"}


def customer_statuses(db, user):
    return dict(db.execute("SELECT currency,status FROM pilot_wallet_controls WHERE user_id=?", (user,)))


def can_add(status, legacy_enabled):
    return status == "open" or (status == "default" and legacy_enabled)


def require_add(db, user, currency, *, legacy_enabled):
    row = db.execute("SELECT status FROM pilot_wallet_controls WHERE user_id=? AND currency=?",
                     (user, currency)).fetchone()
    status = row["status"] if row else "default"
    if not can_add(status, legacy_enabled):
        raise HTTPException(403, f"quant_wallet_{status}" if row else "stocks_only")


def _require_customer(db, owner):
    if type(owner) is not int or not 1 <= owner <= 2**63 - 1:
        raise HTTPException(422, "invalid_wallet_control")
    if not db.execute("SELECT 1 FROM pilot_users WHERE id=? AND role='tester'", (owner,)).fetchone():
        raise HTTPException(404, "customer_not_found")


def _wallets(db, owner=None):
    query = """WITH wallet_keys(user_id,currency) AS (
            SELECT user_id,currency FROM pilot_wallet_controls
            UNION SELECT user_id,currency FROM pilot_quant_wallets
        )
        SELECT k.user_id AS owner,k.currency,COALESCE(c.status,'default') AS status,
               COALESCE(w.balance,0) AS allocated,c.actor,c.updated
        FROM wallet_keys k
        JOIN pilot_users u ON u.id=k.user_id AND u.role='tester'
        LEFT JOIN pilot_wallet_controls c ON c.user_id=k.user_id AND c.currency=k.currency
        LEFT JOIN pilot_quant_wallets w ON w.user_id=k.user_id AND w.currency=k.currency"""
    if owner is None:
        return [dict(row) for row in db.execute(query + " ORDER BY k.user_id,k.currency")]
    rows = {row["currency"]: dict(row) for row in db.execute(query + " WHERE k.user_id=?", (owner,))}
    return [rows.get(currency, {"owner": owner, "currency": currency, "status": "default",
                                 "allocated": 0, "actor": None, "updated": None}) for currency in MARKET_FOR]


def operations_list(db, kind, *, owner=None, offset=0):
    if kind != "quant":
        raise HTTPException(404, "unknown_product_control")
    if owner is not None:
        _require_customer(db, owner)
    return _wallets(db, owner)


def operations_apply(db, kind, action, payload, actor, timestamp):
    if kind != "quant":
        raise HTTPException(404, "unknown_product_control")
    if action not in ACTIONS or set(payload) != {"owner", "currency"}:
        raise HTTPException(422, "invalid_wallet_control")
    owner, currency = payload["owner"], payload["currency"]
    if not isinstance(currency, str) or currency not in MARKET_FOR:
        raise HTTPException(422, "invalid_wallet_control")
    if not db.execute("SELECT 1 FROM pilot_users WHERE id=? AND role='admin'", (actor,)).fetchone():
        raise HTTPException(403, "admin_required")
    _require_customer(db, owner)
    row = db.execute("SELECT balance FROM pilot_quant_wallets WHERE user_id=? AND currency=?",
                     (owner, currency)).fetchone()
    if action == "close" and row and row["balance"] != 0:
        raise HTTPException(409, "quant_wallet_funded")
    status = ACTIONS[action]
    db.execute("""INSERT INTO pilot_wallet_controls(user_id,currency,status,actor,updated) VALUES (?,?,?,?,?)
        ON CONFLICT(user_id,currency) DO UPDATE SET status=excluded.status,actor=excluded.actor,updated=excluded.updated
        WHERE pilot_wallet_controls.status<>excluded.status""", (owner, currency, status, actor, timestamp))
    control = db.execute("SELECT status,actor,updated FROM pilot_wallet_controls WHERE user_id=? AND currency=?",
                         (owner, currency)).fetchone()
    return {"owner": owner, "currency": currency, "allocated": row["balance"] if row else 0, **dict(control)}
