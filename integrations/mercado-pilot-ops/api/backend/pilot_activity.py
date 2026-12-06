"""Read-only activity from the pilot's local main wallets."""

import base64
import hmac
import json

from fastapi import HTTPException

from .market import MARKET_FOR
from .pilot_store import store
from .pilot_trades import funding_available


# FX-funded orders have their own cash/hold ledger. Ordinary stock fills prove
# the cash movement only. Keep archived fills because they were actually booked.
MARKET_PARAMS = {f"{currency.lower()}_market": market for currency, market in MARKET_FOR.items()}
EVENTS = """
markets(market, currency) AS (VALUES (:usd_market, 'USD'), (:mxn_market, 'MXN'), (:ron_market, 'RON')),
events(id, source, event, reference, currency, cash_delta, hold_delta, created, owner, actor) AS (
    SELECT 'stock:' || o.id || ':' || f.quote_at, 'stock', o.side, o.id, m.currency,
           CASE o.side WHEN 'buy' THEN -f.quantity * f.price ELSE f.quantity * f.price END,
           0, f.created, o.user_id, NULL
    FROM pilot_orders o
    JOIN pilot_local_fills f ON f.order_id = o.id
    JOIN markets m ON m.market = o.market
    WHERE o.user_id IN (SELECT id FROM activity_owners) AND o.route = 'local'
      AND NOT EXISTS (SELECT 1 FROM pilot_order_funding p WHERE p.order_id = o.id)

    UNION ALL
    SELECT 'stock:' || o.id || ':order', 'stock', o.side, o.id, m.currency,
           CASE o.side WHEN 'buy' THEN -o.filled_cost ELSE o.filled_cost END, 0, o.updated, o.user_id, NULL
    FROM pilot_orders o JOIN markets m ON m.market = o.market
    WHERE o.user_id IN (SELECT id FROM activity_owners) AND o.route = 'local' AND o.filled_qty > 0 AND o.filled_cost > 0
      AND NOT EXISTS (SELECT 1 FROM pilot_local_fills f WHERE f.order_id = o.id)
      AND NOT EXISTS (SELECT 1 FROM pilot_order_funding p WHERE p.order_id = o.id)

    UNION ALL
    SELECT 'fx:' || e.id || ':' || l.currency, 'fx', e.kind, e.order_id, l.currency,
           SUM(l.cash_delta), SUM(l.hold_delta), e.created, o.user_id, NULL
    FROM pilot_ledger_events e
    JOIN pilot_ledger_entries l ON l.event_id = e.id
    JOIN pilot_orders o ON o.id = e.order_id
    WHERE o.user_id IN (SELECT id FROM activity_owners) AND e.user_id=o.user_id AND o.route = 'local'
    GROUP BY e.id, l.currency
    HAVING SUM(l.cash_delta) <> 0 OR SUM(l.hold_delta) <> 0

    UNION ALL
    SELECT 'quant:' || id, 'quant', action, id, currency,
           CASE action WHEN 'add' THEN -amount ELSE amount END, 0, created, user_id, NULL
    FROM pilot_quant_transfers
    WHERE user_id IN (SELECT id FROM activity_owners) AND action IN ('add', 'remove')

    UNION ALL
    SELECT 'fund:' || s.id || ':' || e.event, 'fund', e.event, s.id, s.currency,
           e.cash_delta, e.hold_delta, e.created, s.user_id, NULL
    FROM pilot_fund_subscriptions s JOIN pilot_fund_events e ON e.subscription_id = s.id
    WHERE s.user_id IN (SELECT id FROM activity_owners)

    UNION ALL
    SELECT 'fund:redeem:' || r.id, 'fund', 'redeem', s.id, s.currency, r.cash, 0, r.created, s.user_id, NULL
    FROM pilot_fund_redemptions r JOIN pilot_fund_subscriptions s ON s.id = r.subscription_id
    WHERE s.user_id IN (SELECT id FROM activity_owners)

    UNION ALL
    SELECT 'fund:mature:' || s.id, 'fund', 'mature', s.id, s.currency, s.amount + t.profit, 0, t.matured, s.user_id, NULL
    FROM pilot_fund_terms t JOIN pilot_fund_subscriptions s ON s.id = t.subscription_id
    WHERE s.user_id IN (SELECT id FROM activity_owners) AND t.matured IS NOT NULL

    UNION ALL
    SELECT 'block:' || o.id || ':' || e.event, 'block', e.event, o.id, o.currency,
           e.cash_delta, e.hold_delta, e.created, o.user_id, e.actor
    FROM pilot_block_orders o JOIN pilot_block_events e ON e.order_id = o.id
    WHERE o.user_id IN (SELECT id FROM activity_owners)

    UNION ALL
    SELECT 'ipo:' || s.id || ':' || e.event, 'ipo', e.event, s.id, s.currency,
           e.cash_delta, e.hold_delta, e.created, s.user_id, NULL
    FROM pilot_ipo_subscriptions s JOIN pilot_ipo_events e ON e.subscription_id = s.id
    WHERE s.user_id IN (SELECT id FROM activity_owners)

    UNION ALL
    SELECT 'capital:' || a.id, 'capital', 'capital_' || a.action, d.operation_id, m.currency,
           d.after_cash - d.before_cash, 0, a.created, a.user_id, a.actor
    FROM pilot_audit a
    JOIN pilot_capital_audit_details d ON d.audit_id = a.id
    JOIN markets m ON m.market = a.market
    WHERE a.user_id IN (SELECT id FROM activity_owners)

    UNION ALL
    SELECT 'request:' || e.id, r.kind, e.action, r.id, r.currency, e.cash_delta, e.hold_delta, e.created, r.user_id, e.actor
    FROM pilot_customer_requests r JOIN pilot_request_events e ON e.request_id=r.id
    WHERE r.user_id IN (SELECT id FROM activity_owners) AND (e.cash_delta<>0 OR e.hold_delta<>0)

    UNION ALL
    SELECT 'loan:' || e.id, 'loan', e.action, l.id, l.currency, e.cash_delta, 0, e.created, l.user_id, e.actor
    FROM pilot_loans l JOIN pilot_loan_events e ON e.loan_id=l.id
    WHERE l.user_id IN (SELECT id FROM activity_owners) AND e.cash_delta<>0
)
"""

TRANSACTIONS = "WITH activity_owners(id) AS (VALUES (:owner)), " + EVENTS + """
SELECT id, source, event, reference, currency, cash_delta, hold_delta, created
FROM events
WHERE (:currency IS NULL OR currency = :currency)
  AND (:order_id IS NULL OR (source IN ('stock', 'fx') AND reference = :order_id))
  AND (:before_created IS NULL OR (created, id) < (:before_created, :before_id))
ORDER BY created DESC, id DESC
LIMIT :page_size
"""


def cursor_signature(session, body):
    return hmac.digest(session.encode("ascii"), body.encode("ascii"), "sha256").hex()


def encode_cursor(session, scope, row):
    boundary = json.dumps([scope, row["created"], row["id"]], separators=(",", ":")).encode()
    body = "v1." + base64.urlsafe_b64encode(boundary).decode("ascii").rstrip("=")
    return f"{body}.{cursor_signature(session, body)}"


def decode_cursor(cursor, session, scope):
    if cursor is None:
        return None, None
    body, _, signature = cursor.rpartition(".")
    if not cursor.isascii() or not body.startswith("v1."):
        raise HTTPException(422, "invalid_cursor")
    if not hmac.compare_digest(signature, cursor_signature(session, body)):
        raise HTTPException(422, "invalid_cursor")
    payload = body[3:]
    try:
        cursor_scope, created, identifier = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, TypeError) as error:
        raise HTTPException(422, "invalid_cursor") from error
    if (cursor_scope != scope or type(created) is not int or not 0 <= created <= 2**63 - 1
            or not isinstance(identifier, str) or not 0 < len(identifier) <= 160):
        raise HTTPException(422, "invalid_cursor")
    return created, identifier


def transactions(owner, session, currency, cursor, limit, order_id=None, *, authorize=None):
    scope = [currency, order_id] if order_id is not None else currency
    before_created, before_id = decode_cursor(cursor, session, scope)
    params = {"owner": owner, "currency": currency, "order_id": order_id, "before_created": before_created,
              "before_id": before_id, "page_size": limit + 1, **MARKET_PARAMS}
    with store() as db:
        db.execute("PRAGMA query_only=ON")
        if authorize is not None:
            authorize(db)
        available = funding_available(db, owner)
        rows = db.execute(TRANSACTIONS, params).fetchall()
    page = rows[:limit]
    next_cursor = encode_cursor(session, scope, page[-1]) if len(rows) > limit else None
    return {"available": available, "events": [dict(row) for row in page], "next_cursor": next_cursor}
