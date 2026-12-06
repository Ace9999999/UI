"""Additive, repeatable migrations for the pilot database."""

FX_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_fx_quotes (
        id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES pilot_users(id),
        order_id TEXT NOT NULL, fingerprint TEXT NOT NULL, total INTEGER NOT NULL CHECK(total > 0),
        plan TEXT NOT NULL, rates TEXT NOT NULL, rate_source TEXT, rate_date TEXT,
        created INTEGER NOT NULL, expires INTEGER NOT NULL, order_expires INTEGER,
        used_order TEXT REFERENCES pilot_orders(id)
    )""",
    "CREATE INDEX IF NOT EXISTS pilot_fx_quotes_expiry ON pilot_fx_quotes(expires)",
    """CREATE TABLE IF NOT EXISTS pilot_order_funding (
        order_id TEXT PRIMARY KEY REFERENCES pilot_orders(id), quote_id TEXT NOT NULL UNIQUE REFERENCES pilot_fx_quotes(id),
        expires INTEGER, target TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_order_funding_legs (
        order_id TEXT NOT NULL REFERENCES pilot_order_funding(order_id), priority INTEGER NOT NULL,
        currency TEXT NOT NULL, reserved INTEGER NOT NULL CHECK(reserved > 0),
        spent INTEGER NOT NULL DEFAULT 0 CHECK(spent >= 0), released INTEGER NOT NULL DEFAULT 0 CHECK(released >= 0),
        target_budget INTEGER NOT NULL CHECK(target_budget > 0),
        PRIMARY KEY(order_id, currency), CHECK(spent + released <= reserved)
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_ledger_events (
        id INTEGER PRIMARY KEY, event_key TEXT NOT NULL UNIQUE, user_id INTEGER NOT NULL REFERENCES pilot_users(id),
        order_id TEXT NOT NULL REFERENCES pilot_orders(id), kind TEXT NOT NULL, created INTEGER NOT NULL,
        actor INTEGER REFERENCES pilot_users(id)
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_ledger_entries (
        event_id INTEGER NOT NULL REFERENCES pilot_ledger_events(id), line INTEGER NOT NULL,
        currency TEXT NOT NULL, cash_delta INTEGER NOT NULL, hold_delta INTEGER NOT NULL,
        component TEXT NOT NULL, PRIMARY KEY(event_id, line)
    )""",
    "CREATE INDEX IF NOT EXISTS pilot_ledger_owner ON pilot_ledger_events(user_id,id)",
)


EXECUTION_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_local_orders (
        order_id TEXT PRIMARY KEY REFERENCES pilot_orders(id), session_start INTEGER NOT NULL,
        session_end INTEGER NOT NULL CHECK(session_end > session_start), quote TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_local_fills (
        order_id TEXT NOT NULL REFERENCES pilot_local_orders(order_id), quote_at INTEGER NOT NULL,
        quantity INTEGER NOT NULL CHECK(quantity > 0), price INTEGER NOT NULL CHECK(price > 0),
        source TEXT NOT NULL, created INTEGER NOT NULL, PRIMARY KEY(order_id, quote_at)
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_quant_wallets (
        user_id INTEGER NOT NULL REFERENCES pilot_users(id), currency TEXT NOT NULL,
        balance INTEGER NOT NULL CHECK(balance >= 0), PRIMARY KEY(user_id,currency)
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_quant_transfers (
        id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES pilot_users(id), currency TEXT NOT NULL,
        action TEXT NOT NULL CHECK(action IN ('add', 'remove', 'reset')), amount INTEGER NOT NULL CHECK(amount > 0),
        created INTEGER NOT NULL, actor INTEGER REFERENCES pilot_users(id)
    )""",
    "CREATE INDEX IF NOT EXISTS pilot_quant_history ON pilot_quant_transfers(user_id,created)",
)


FUND_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_fund_subscriptions (
        id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES pilot_users(id),
        fund_id TEXT NOT NULL, currency TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount > 0),
        nav INTEGER NOT NULL CHECK(nav > 0), units INTEGER NOT NULL CHECK(units > 0),
        status TEXT NOT NULL CHECK(status IN ('pending','confirmed','cancelled','reset')),
        created INTEGER NOT NULL, confirm_at INTEGER NOT NULL, updated INTEGER NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS pilot_fund_owner ON pilot_fund_subscriptions(user_id,currency,status)",
    "CREATE INDEX IF NOT EXISTS pilot_fund_due ON pilot_fund_subscriptions(status,confirm_at)",
    """CREATE TABLE IF NOT EXISTS pilot_fund_events (
        subscription_id TEXT NOT NULL REFERENCES pilot_fund_subscriptions(id),
        event TEXT NOT NULL CHECK(event IN ('freeze','confirm','cancel','reset')),
        cash_delta INTEGER NOT NULL, hold_delta INTEGER NOT NULL, units_delta INTEGER NOT NULL,
        created INTEGER NOT NULL, actor INTEGER REFERENCES pilot_users(id), PRIMARY KEY(subscription_id,event)
    )""",
)


BLOCK_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_block_orders (
        id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES pilot_users(id), offer_id TEXT NOT NULL,
        market TEXT NOT NULL, symbol TEXT NOT NULL, currency TEXT NOT NULL,
        quantity INTEGER NOT NULL CHECK(quantity > 0), price INTEGER NOT NULL CHECK(price > 0),
        status TEXT NOT NULL CHECK(status IN ('pending','filled','cancelled','expired')),
        created INTEGER NOT NULL, expires INTEGER NOT NULL CHECK(expires > created), updated INTEGER NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS pilot_block_owner ON pilot_block_orders(user_id,currency,status,expires)",
    "CREATE INDEX IF NOT EXISTS pilot_block_due ON pilot_block_orders(status,expires)",
    """CREATE TABLE IF NOT EXISTS pilot_block_events (
        order_id TEXT NOT NULL REFERENCES pilot_block_orders(id),
        event TEXT NOT NULL CHECK(event IN ('freeze','fill','cancel','expire','reset')),
        cash_delta INTEGER NOT NULL, hold_delta INTEGER NOT NULL, created INTEGER NOT NULL,
        actor INTEGER REFERENCES pilot_users(id), PRIMARY KEY(order_id,event)
    )""",
)


IPO_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_ipo_offers (
        id TEXT PRIMARY KEY, title_es TEXT NOT NULL, title_ro TEXT NOT NULL, currency TEXT NOT NULL,
        price INTEGER NOT NULL CHECK(price > 0), supply INTEGER NOT NULL CHECK(supply > 0),
        max_quantity INTEGER NOT NULL CHECK(max_quantity > 0), opens INTEGER NOT NULL,
        closes INTEGER NOT NULL CHECK(closes > opens), allocates INTEGER NOT NULL CHECK(allocates >= closes), settled_at INTEGER
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_ipo_subscriptions (
        id TEXT PRIMARY KEY, offer_id TEXT NOT NULL REFERENCES pilot_ipo_offers(id),
        user_id INTEGER NOT NULL REFERENCES pilot_users(id), currency TEXT NOT NULL,
        quantity INTEGER NOT NULL CHECK(quantity > 0), price INTEGER NOT NULL CHECK(price > 0),
        allocated INTEGER NOT NULL DEFAULT 0 CHECK(allocated >= 0 AND allocated <= quantity),
        status TEXT NOT NULL CHECK(status IN ('pending','settled','reset')),
        created INTEGER NOT NULL, updated INTEGER NOT NULL
    )""",
    """CREATE UNIQUE INDEX IF NOT EXISTS pilot_ipo_active ON pilot_ipo_subscriptions(offer_id,user_id)
        WHERE status IN ('pending','settled')""",
    "CREATE INDEX IF NOT EXISTS pilot_ipo_owner ON pilot_ipo_subscriptions(user_id,currency,status)",
    """CREATE TABLE IF NOT EXISTS pilot_ipo_events (
        subscription_id TEXT NOT NULL REFERENCES pilot_ipo_subscriptions(id),
        event TEXT NOT NULL CHECK(event IN ('freeze','allocate','release','reset')),
        cash_delta INTEGER NOT NULL, hold_delta INTEGER NOT NULL, shares_delta INTEGER NOT NULL,
        created INTEGER NOT NULL, actor INTEGER REFERENCES pilot_users(id), PRIMARY KEY(subscription_id,event)
    )""",
)


OPERATIONS_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_managed_invites (
        id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE REFERENCES pilot_invites(fingerprint),
        created_by INTEGER NOT NULL REFERENCES pilot_users(id), created INTEGER NOT NULL,
        expires INTEGER NOT NULL, disabled INTEGER, disabled_by INTEGER REFERENCES pilot_users(id)
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_capital_operations (
        id TEXT PRIMARY KEY, actor INTEGER NOT NULL REFERENCES pilot_users(id),
        owner INTEGER NOT NULL REFERENCES pilot_users(id), action TEXT NOT NULL, market TEXT NOT NULL,
        amount INTEGER, reason TEXT NOT NULL, created INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_capital_audit_details (
        audit_id INTEGER PRIMARY KEY REFERENCES pilot_audit(id),
        operation_id TEXT NOT NULL REFERENCES pilot_capital_operations(id),
        before_initial INTEGER NOT NULL, after_initial INTEGER NOT NULL,
        before_cash INTEGER NOT NULL, after_cash INTEGER NOT NULL,
        before_available INTEGER NOT NULL, after_available INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_market_health (
        market TEXT PRIMARY KEY, source TEXT NOT NULL, status TEXT NOT NULL,
        quote_at INTEGER, checked_at INTEGER NOT NULL, last_success_at INTEGER, failure TEXT
    )""",
)


CONSOLE_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_disabled_accounts (
        user_id INTEGER PRIMARY KEY REFERENCES pilot_users(id), actor INTEGER REFERENCES pilot_users(id),
        reason TEXT NOT NULL, created INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_content (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('news','guide')), market TEXT,
        day TEXT NOT NULL, source TEXT NOT NULL, url TEXT NOT NULL,
        title_es TEXT NOT NULL, body_es TEXT NOT NULL, title_ro TEXT NOT NULL, body_ro TEXT NOT NULL,
        title_zh TEXT NOT NULL, body_zh TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('draft','published')),
        created INTEGER NOT NULL, updated INTEGER NOT NULL, actor INTEGER NOT NULL REFERENCES pilot_users(id)
    )""",
)


def migrate_pilot(db):
    from . import (pilot_block_passwords, pilot_delegated_trades, pilot_ipo, pilot_offer_controls, pilot_stock_controls,
                   pilot_suboperators, pilot_totp, pilot_wallet_controls)

    from .pilot_engagement import ENGAGEMENT_SCHEMA
    from .pilot_price_alerts import SCHEMA as PRICE_ALERTS_SCHEMA
    from .pilot_requests_schema import REQUESTS_SCHEMA
    from .pilot_profile_requests import PIN_APPROVAL_SCHEMA, SCHEMA as PROFILE_REQUESTS_SCHEMA
    from . import pilot_customer_controls, pilot_loans, pilot_mirror

    db.execute("CREATE TABLE IF NOT EXISTS pilot_schema_versions (version INTEGER PRIMARY KEY)")
    versions = {row[0] for row in db.execute("SELECT version FROM pilot_schema_versions")}
    migrations = (
        (1, FX_SCHEMA), (2, EXECUTION_SCHEMA), (3, FUND_SCHEMA), (4, BLOCK_SCHEMA),
        (5, IPO_SCHEMA), (6, OPERATIONS_SCHEMA), (7, ("DELETE FROM pilot_sessions",)), (8, CONSOLE_SCHEMA),
        (9, ENGAGEMENT_SCHEMA), (10, REQUESTS_SCHEMA),
        (11, pilot_stock_controls.SCHEMA + pilot_wallet_controls.SCHEMA + pilot_offer_controls.SCHEMA),
        (12, (
            """CREATE TABLE IF NOT EXISTS pilot_fund_redemptions (
                id TEXT PRIMARY KEY, subscription_id TEXT NOT NULL REFERENCES pilot_fund_subscriptions(id),
                units INTEGER NOT NULL CHECK(units>0), cash INTEGER NOT NULL CHECK(cash>0), created INTEGER NOT NULL
            )""",
            "CREATE INDEX IF NOT EXISTS pilot_fund_redemption_subscription ON pilot_fund_redemptions(subscription_id)",
        )),
        (13, pilot_suboperators.SCHEMA),
        (14, pilot_stock_controls.EXTRA_SCHEMA),
        (15, (
            """CREATE TABLE IF NOT EXISTS pilot_fund_terms (
                subscription_id TEXT PRIMARY KEY REFERENCES pilot_fund_subscriptions(id),
                tier INTEGER NOT NULL CHECK(tier>=0), days INTEGER NOT NULL CHECK(days>0),
                profit INTEGER NOT NULL CHECK(profit>=0), due INTEGER, matured INTEGER,
                CHECK(matured IS NULL OR (due IS NOT NULL AND matured>=due))
            )""",
            "CREATE INDEX IF NOT EXISTS pilot_fund_terms_due ON pilot_fund_terms(due) WHERE matured IS NULL",
        )),
        (16, (
            """CREATE TABLE IF NOT EXISTS pilot_block_terms (
                order_id TEXT PRIMARY KEY REFERENCES pilot_block_orders(id),
                days INTEGER NOT NULL CHECK(days>0), locked_until INTEGER, released INTEGER
            )""",
        )),
        (17, pilot_block_passwords.SCHEMA),
        (18, pilot_delegated_trades.SCHEMA),
        (19, pilot_suboperators.PERMISSIONS_SCHEMA),
        (20, pilot_totp.SCHEMA),
        (21, pilot_stock_controls.ETF_SCHEMA),
        (22, pilot_delegated_trades.CANCELLATION_SCHEMA),
        (23, PROFILE_REQUESTS_SCHEMA + pilot_ipo.DELIVERY_SCHEMA),
        (24, pilot_customer_controls.SCHEMA + pilot_loans.SCHEMA + pilot_mirror.SCHEMA),
        (25, PIN_APPROVAL_SCHEMA),
        (26, PRICE_ALERTS_SCHEMA),
    )
    for version, schema in migrations:
        if version not in versions:
            for sql in schema:
                db.execute(sql)
            if version == 24:
                for (operator,) in db.execute("SELECT user_id FROM pilot_suboperators").fetchall():
                    pilot_customer_controls.invite_code(db, operator)
            db.execute("INSERT INTO pilot_schema_versions VALUES (?)", (version,))
