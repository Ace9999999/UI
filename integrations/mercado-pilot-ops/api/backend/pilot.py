import hmac
import ipaddress
import os
import sqlite3
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, model_validator

from .market import MARKETS, candles
from . import (pilot_activity, pilot_blocks, pilot_console, pilot_funds, pilot_fx, pilot_ipo, pilot_margin, pilot_news,
               pilot_customer_controls, pilot_offer_controls, pilot_quant, pilot_session, pilot_stock_controls,
               pilot_suboperators, pilot_totp)
from .paper import BrokerError, mapping_valid, paper_for, price_units
from .pilot_data import data, local_market, market_source
from .pilot_store import (SESSION_ROLES, attempt, create_session, identity, now, password_hash,
                          session_fingerprint, session_key, store, verify_password)
from .pilot_trades import (LIVE_STATES, TERMINAL, apply_fill, available_shares, book_local, cancel_local_order, eligible_price, find_quote,
                           filter_stock_catalog, funding_available, local_order_snapshot, match_price, match_with_session, order_row,
                           public_order, record_local_order, replay, require_chart_access, reserved_cash, send_paper,
                           settle_local_limits, snapshot, sync_paper, wallet)

router = APIRouter(prefix="/api/pilot", tags=["private pilot"])
security = HTTPBearer(auto_error=False)
Market = Literal["MX", "RO", "US"]
Route = Literal["local", "paper"]
Currency = Literal["MXN", "RON", "USD"]


class Login(BaseModel):
    login: str = Field(min_length=1, max_length=190)
    password: str = Field(min_length=1, max_length=128)


class Register(Login):
    password: str = Field(min_length=12, max_length=128)
    invite: str = Field(min_length=1, max_length=256)
    region: Literal["MX", "RO"] | None = None


class PasswordChange(BaseModel):
    id: UUID | None = None
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class Watch(BaseModel):
    enabled: bool


class Order(BaseModel):
    id: UUID
    market: Market
    route: Route
    symbol: str = Field(pattern=r"^[A-Z0-9]{1,12}$")
    side: Literal["buy", "sell"]
    kind: Literal["market", "limit"]
    quantity: int = Field(strict=True, ge=1, le=10000)
    limit_price: int | None = Field(default=None, strict=True, ge=1, le=100_000_000)
    funding_quote_id: UUID | None = None

    @model_validator(mode="after")
    def valid_price(self):
        if (self.kind == "limit") != (self.limit_price is not None):
            raise ValueError("Invalid limit price")
        if self.funding_quote_id is not None and (self.route != "local" or self.side != "buy"):
            raise ValueError("Funding quotes only apply to local buys")
        return self


class Capital(BaseModel):
    action: Literal["allocate", "reset"]
    market: Literal["MX", "RO", "US", "ALL"]
    amount: int | None = Field(default=None, strict=True, ge=0, le=100_000_000)

    @model_validator(mode="after")
    def valid_amount(self):
        if self.action == "allocate" and (self.market == "ALL" or self.amount is None):
            raise ValueError("Allocation requires a currency account and amount")
        return self


class QuantAllocation(BaseModel):
    id: UUID
    currency: Currency
    action: Literal["add", "remove"]
    amount: int = Field(strict=True, ge=1, le=100_000_000)


class FundSubscription(BaseModel):
    id: UUID
    amount: int = Field(strict=True, ge=1, le=100_000_000)
    tier: int | None = Field(default=None, strict=True, ge=0, lt=12)


class FundRedemption(BaseModel):
    id: UUID
    units: int = Field(strict=True, ge=1, le=1_000_000_000_000)


class PricedQuantity(BaseModel):
    id: UUID
    quantity: int = Field(strict=True, ge=1, le=10_000)
    price: int = Field(strict=True, ge=1, le=100_000_000)


class BlockOrder(PricedQuantity):
    participation_password: pilot_blocks.pilot_block_passwords.ParticipationPassword | None = None


class MarginEstimate(BaseModel):
    currency: Currency
    principal: int = Field(strict=True, ge=1, le=100_000_000)
    days: int = Field(strict=True, ge=1, le=pilot_margin.DAYS_PER_YEAR)
    drop_bps: int = Field(strict=True, ge=0, le=pilot_margin.BASIS)


def resolve_session(credentials, scope):
    if not credentials or credentials.scheme.lower() != "bearer" or len(credentials.credentials) > 128:
        raise HTTPException(401, "session_expired")
    key = session_key(credentials.credentials, scope)
    with store() as db:
        user = db.execute("""SELECT u.id, u.login, u.role FROM pilot_users u JOIN pilot_sessions s ON u.id=s.user_id
            WHERE s.token=? AND s.expires>?
            AND NOT EXISTS (SELECT 1 FROM pilot_disabled_accounts d WHERE d.user_id=u.id)""", (key, now())).fetchone()
        if user and user["role"] == "suboperator" and not pilot_suboperators.enabled(db, user["id"]):
            user = None
        if user and scope == "customer" and pilot_customer_controls.blocked(db, user["id"]):
            user = None
    if not user or user["role"] not in SESSION_ROLES[scope]:
        raise HTTPException(401, "session_expired")
    return {**dict(user), "session": key}


def who(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)]):
    return resolve_session(credentials, "customer")


def operations_user(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)]):
    return resolve_session(credentials, "operations")


def admin(user: Annotated[dict, Depends(operations_user)]):
    if user["role"] != "admin":
        raise HTTPException(403, "admin_required")
    return user


User = Annotated[dict, Depends(who)]
Admin = Annotated[dict, Depends(admin)]


def full_operator(user: Annotated[dict, Depends(operations_user)]):
    if user["role"] == "suboperator":
        raise HTTPException(403, "operator_required")
    return user


FullOperator = Annotated[dict, Depends(full_operator)]


def register_session(db, user, scope):
    return {"token": create_session(db, user["id"], scope), "role": user["role"]}


def source_network(host):
    """One IPv6 subscriber holds a whole /64, so those addresses count as one source."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if address.version == 4 or address.ipv4_mapped:
        return host
    return str(ipaddress.ip_network((address, 64), strict=False))


def throttle(action, request, login=None):
    host = source_network(request.client.host) if request.client else "local"
    keys = [f"{action}:host:{host}"]
    if login:
        keys.append(f"{action}:account:{login}")
    attempt(*keys)


def usable_invite(db, code, login, managed_only):
    fingerprint = session_fingerprint(code.strip().upper())
    issued = db.execute("""SELECT i.region, m.id, m.expires, m.disabled
        FROM pilot_invites i LEFT JOIN pilot_managed_invites m USING (fingerprint)
        WHERE i.fingerprint=? AND i.redeemed_by IS NULL""", (fingerprint,)).fetchone()
    registered_phone = login.startswith("+")
    if (not issued or (issued["id"] is None and (managed_only or not registered_phone))
            or (issued["id"] is not None and (issued["disabled"] is not None or issued["expires"] <= now()))
            or (registered_phone and not login.startswith({"MX": "+52", "RO": "+40"}[issued["region"]]))):
        raise HTTPException(403, "invalid_invite")
    return fingerprint


@router.post("/register", status_code=201)
def register(payload: Register, request: Request):
    login = identity(payload.login)
    throttle("register", request, login)
    code_only = os.environ.get("PILOT_SUBOPERATOR_INVITES_ONLY") == "1"
    if code_only or (len(payload.invite.strip()) == 6 and payload.invite.strip().isascii() and payload.invite.strip().isdigit()):
        with store() as db:
            pilot_customer_controls.invited_by(db, payload.invite)
        hashed = password_hash(payload.password)
        with store(write=True) as db:
            operator = pilot_customer_controls.invited_by(db, payload.invite)
            customer = pilot_customer_controls.create_customer(db, login, hashed, operator=operator,
                                                              region=payload.region or "MX")
            return register_session(db, {"id": customer, "role": "tester"}, "customer")
    invite = os.environ.get("PILOT_INVITE_CODE", "")
    beta = os.environ.get("PILOT_TUNNEL_MODE") == "invite"
    managed_only = beta and os.environ.get("PILOT_MANAGED_INVITES_ONLY") == "1"
    shared = len(invite) >= 8 and hmac.compare_digest(invite.encode(), payload.invite.encode())
    if not beta and len(invite) < 8:
        raise HTTPException(503, "signup_closed")
    if not beta and not shared:
        raise HTTPException(403, "invalid_invite")
    needs_invite = beta and (not shared or managed_only)
    if needs_invite:
        # Refuse a bad code before paying for the password hash.
        with store() as db:
            usable_invite(db, payload.invite, login, managed_only)
    hashed = password_hash(payload.password)
    with store(write=True) as db:
        if needs_invite:
            # Checked again inside the write transaction, so a code is redeemed once.
            fingerprint = usable_invite(db, payload.invite, login, managed_only)
        customer = pilot_customer_controls.create_customer(db, login, hashed)
        if needs_invite:
            db.execute("UPDATE pilot_invites SET redeemed_by=? WHERE fingerprint=?", (customer, fingerprint))
        return register_session(db, {"id": customer, "role": "tester"}, "customer")


@router.post("/login")
def login(payload: Login, request: Request):
    return authenticate(payload, request, "customer")


def authenticate(payload, request, scope):
    name = identity(payload.login)
    # Separate counters, so failures on the public login cannot lock out the private one.
    throttle(f"login:{scope}", request, name)
    with store() as db:
        user = db.execute("""SELECT id,password,role FROM pilot_users u WHERE login=?
            AND NOT EXISTS (SELECT 1 FROM pilot_disabled_accounts d WHERE d.user_id=u.id)""", (name,)).fetchone()
    if not verify_password(payload.password, user["password"] if user else None):
        raise HTTPException(401, "bad_login")
    if user["role"] not in SESSION_ROLES[scope]:
        # The public login must not reveal that an operations password is correct.
        if scope == "customer":
            raise HTTPException(401, "bad_login")
        raise HTTPException(403, "operator_required")
    with store(write=True) as db:
        current = db.execute("""SELECT id,role FROM pilot_users u WHERE id=? AND password=? AND role=?
            AND NOT EXISTS (SELECT 1 FROM pilot_disabled_accounts d WHERE d.user_id=u.id)""",
                             (user["id"], user["password"], user["role"])).fetchone()
        if current is None:
            raise HTTPException(401, "bad_login")
        if scope == "customer" and pilot_customer_controls.blocked(db, user["id"]):
            raise HTTPException(401, "bad_login")
        if scope == "operations":
            if user["role"] == "suboperator" and not pilot_suboperators.enabled(db, user["id"]):
                raise HTTPException(401, "bad_login")
            pilot_totp.verify_login(db, user["id"], payload.totp_code)
        return register_session(db, current, scope)


@router.post("/logout")
def logout(user: User):
    return revoke_session(user)


@router.put("/security/password")
def change_password(payload: PasswordChange, request: Request, user: User):
    from .pilot_profile_requests import request_password

    throttle("password", request, user["login"])
    return request_password(user, payload)


def revoke_session(user):
    with store(write=True) as db:
        db.execute("DELETE FROM pilot_sessions WHERE token=?", (user["session"],))
    return {"ok": True}


def stocks_only():
    return os.environ.get("PILOT_STOCKS_ONLY") == "1"


def extended_products():
    """The simulated side products. Opening them keeps the stock pilot's other limits."""
    return not stocks_only() or os.environ.get("PILOT_EXTENDED_PRODUCTS") == "1"


def require_extended_products():
    if not extended_products():
        raise HTTPException(403, "stocks_only")


@router.get("/me")
def me(user: User):
    from .pilot_loans import available as loans_available

    restricted = stocks_only()
    extended = user["role"] == "tester" and extended_products()
    quant_available = False
    display_name = None
    profile_options = {}
    offers = dict.fromkeys(("fund", "block", "ipo"), extended)
    if user["role"] == "tester":
        with store() as db:
            name = db.execute("SELECT name FROM pilot_customer_names WHERE user_id=?", (user["id"],)).fetchone()
            display_name = name[0] if name else None
            flags = pilot_customer_controls.current(db, user["id"])
            profile_options = {"vip_level": flags["vip_level"], "withdrawals_blocked": flags["withdrawals_blocked"],
                               "loans_available": loans_available(db, user["id"])}
            quant_available = pilot_quant.customer_has_wallet_access(db, user["id"], legacy_enabled=extended)
            if not extended:
                timestamp = now()
                offers = {kind: pilot_offer_controls.customer_has_access(db, kind, user["id"], timestamp) for kind in offers}
    return {"id": user["id"], "login": user["login"], "display_name": display_name, "role": user["role"], **profile_options,
            "auto_fx": user["role"] == "tester" and pilot_fx.enabled(),
            "stocks_only": restricted, "quant_available": quant_available, "funds_available": offers["fund"],
            "blocks_available": offers["block"], "ipo_available": offers["ipo"],
            "margin_available": extended, "stock_snapshots": True,
            "password_change_available": True, "profile_reviews_available": True, "notifications_available": True,
            "support_available": True, "simulated_requests_available": True,
            "paper_available": extended and not restricted and paper_for(user["login"]) is not None}


@router.get("/funding/transactions")
def funding_transactions(user: User, response: Response, currency: Currency | None = None,
                         cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
                         limit: Annotated[int, Query(ge=1, le=50)] = 10,
                         order_id: UUID | None = None):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    response.headers["Cache-Control"] = "no-store"
    return pilot_activity.transactions(user["id"], user["session"], currency, cursor, limit,
                                       str(order_id) if order_id is not None else None)


@router.get("/quant")
def quant_wallets(user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    with store() as db:
        return pilot_quant.quant_state(db, user["id"], legacy_enabled=extended_products())


@router.post("/quant/allocations")
def quant_allocation(payload: QuantAllocation, user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    with store(write=True) as db:
        return pilot_quant.transfer(db, user["id"], payload, legacy_enabled=extended_products())


@router.get("/funds")
def funds(user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    owner = user["id"]
    with store(write=True) as db:
        timestamp = now()
        pilot_funds.settle(db, timestamp, owner)
        return pilot_funds.state(db, owner, funding_available(db, owner), timestamp, legacy_enabled=extended_products())


@router.post("/funds/{fund_id}/subscriptions")
def subscribe_fund(fund_id: str, payload: FundSubscription, user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    owner = user["id"]
    legacy = extended_products()
    with store(write=True) as db:
        timestamp = now()
        pilot_funds.settle(db, timestamp, owner)
        order = pilot_funds.subscribe(db, owner, fund_id, str(payload.id), payload.amount, timestamp,
                                     funding_available(db, owner), legacy_enabled=legacy, tier=payload.tier)
        return {"subscription": order, **pilot_funds.state(db, owner, funding_available(db, owner), timestamp,
                                                          legacy_enabled=legacy)}


@router.post("/funds/subscriptions/{identifier}/cancel")
def cancel_fund(identifier: UUID, user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    owner = user["id"]
    with store(write=True) as db:
        timestamp = now()
        order = pilot_funds.cancel(db, owner, str(identifier), timestamp)
        return {"subscription": order, **pilot_funds.state(db, owner, funding_available(db, owner), timestamp,
                                                          legacy_enabled=extended_products())}


@router.post("/funds/subscriptions/{identifier}/redeem")
def redeem_fund(identifier: UUID, payload: FundRedemption, user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    owner, timestamp = user["id"], now()
    with store(write=True) as db:
        pilot_funds.settle(db, timestamp, owner)
        result = pilot_funds.redeem(db, owner, str(identifier), str(payload.id), payload.units, timestamp)
        state = pilot_funds.state(db, owner, funding_available(db, owner), timestamp, legacy_enabled=extended_products())
        return {"redemption": result, **state}


@router.get("/block-trades")
def block_trades(user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    owner = user["id"]
    with store(write=True) as db:
        timestamp = now()
        pilot_blocks.expire(db, timestamp, owner)
        return pilot_blocks.state(db, owner, funding_available(db, owner), timestamp, legacy_enabled=extended_products())


@router.post("/block-trades/{offer_id}/orders")
def create_block(offer_id: str, payload: BlockOrder, user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    owner = user["id"]
    legacy = extended_products()
    with store(write=True) as db:
        timestamp = now()
        pilot_blocks.expire(db, timestamp, owner)
        try:
            order = pilot_blocks.create(db, owner, offer_id, str(payload.id), payload.quantity, payload.price,
                                        timestamp, funding_available(db, owner), legacy_enabled=legacy,
                                        participation_password=payload.participation_password)
        except pilot_blocks.pilot_block_passwords.ParticipationDenied as failure:
            denial = failure
        else:
            return {"order": order, **pilot_blocks.state(db, owner, funding_available(db, owner), timestamp,
                                                        legacy_enabled=legacy)}
    raise denial


@router.post("/block-trades/orders/{identifier}/{action}")
def finish_block(identifier: UUID, action: Literal["confirm", "cancel"], user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    owner = user["id"]
    with store(write=True) as db:
        timestamp = now()
        pilot_blocks.expire(db, timestamp, owner)
        order = pilot_blocks.find_order(db, owner, str(identifier))
        if order["status"] != "pending":
            result = pilot_blocks.public(order)
        elif action == "confirm":
            pilot_blocks.require_self_confirm(db, order)
            require_extended_products()
            fill = dict(order) | {"route": "local", "side": "buy", "filled_qty": 0, "filled_cost": 0}
            apply_fill(db, fill, order["quantity"], order["price"] * order["quantity"])
            result = pilot_blocks.finish(db, order, "filled", "fill", timestamp)
        else:
            result = pilot_blocks.finish(db, order, "cancelled", "cancel", timestamp)
        state = pilot_blocks.state(db, owner, funding_available(db, owner), timestamp, legacy_enabled=extended_products())
        result = next((item for item in state["orders"] if item["id"] == result["id"]), result)
        return {"order": result, **state}


@router.get("/ipos")
def ipo_offers(user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    owner = user["id"]
    with store(write=True) as db:
        timestamp = now()
        pilot_ipo.settle(db, timestamp)
        return pilot_ipo.state(db, owner, funding_available(db, owner), timestamp, legacy_enabled=extended_products())


@router.post("/ipos/{offer_id}/subscriptions")
def subscribe_ipo(offer_id: str, payload: PricedQuantity, user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    owner = user["id"]
    legacy = extended_products()
    with store(write=True) as db:
        timestamp = now()
        pilot_ipo.settle(db, timestamp)
        order = pilot_ipo.subscribe(db, owner, offer_id, str(payload.id), payload.quantity, payload.price,
                                    timestamp, funding_available(db, owner), legacy_enabled=legacy)
        return {"subscription": order, **pilot_ipo.state(db, owner, funding_available(db, owner), timestamp,
                                                        legacy_enabled=legacy)}


@router.post("/ipos/subscriptions/{identifier}/cancel")
def cancel_ipo(identifier: UUID, user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    owner, timestamp = user["id"], now()
    with store(write=True) as db:
        subscription = pilot_ipo.cancel(db, owner, str(identifier), timestamp)
        return {"subscription": subscription,
                **pilot_ipo.state(db, owner, funding_available(db, owner), timestamp, legacy_enabled=extended_products())}


@router.get("/margin/eligibility")
def margin_eligibility(user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    require_extended_products()
    with store() as db:
        return pilot_margin.eligibility(funding_available(db, user["id"]))


@router.post("/margin/estimate")
def margin_estimate(payload: MarginEstimate, user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_identity")
    require_extended_products()
    with store() as db:
        return pilot_margin.estimate(payload.currency, payload.principal, payload.days, payload.drop_bps,
                                     funding_available(db, user["id"]))


@router.get("/content")
def content(user: User):
    with store() as db:
        return pilot_console.published(db)


@router.get("/news")
def news(_user: User):
    return pilot_news.latest()


@router.get("/markets")
def markets(_user: User):
    timestamp = now()
    groups = []
    for code, meta in MARKETS.items():
        assets = replay(code, timestamp)
        if local_market(code):
            session = pilot_session.regular_session(code, timestamp)
            opened = bool(session and session[0] <= timestamp < session[1])
            for asset in assets:
                if not opened:
                    asset["trading_state"] = "closed"
                elif asset.get("source") == "twelve_data_eod" or asset.get("match_price") is None:
                    asset["trading_state"] = "unavailable"
                else:
                    asset["trading_state"] = "available"
        groups.append({"code": code, **meta, "assets": assets})
    with store() as db:
        for group in groups:
            group["assets"], group["exit_assets"] = filter_stock_catalog(db, _user["id"], group["code"], group["assets"])
    return {"source": "mixed" if any(map(local_market, MARKETS)) else "demo_replay", "asof": timestamp,
            "markets": groups}


@router.get("/chart/{market}/{symbol}")
def chart(market: Market, symbol: str, _user: User, interval: Literal["5M", "15M", "1H", "4H", "1D", "1W"] = "1H"):
    with store() as db:
        require_chart_access(db, _user["id"], market, symbol)
    asset = find_quote(market, symbol)
    if local_market(market):
        if asset.get("operator_added"):
            return {"candles": [], "source": "disabled"}
        return {"candles": data.chart(market, symbol, interval), "source": market_source(market)}
    return {"candles": candles(market, asset, interval), "source": "demo_replay"}


@router.get("/portfolio")
def portfolio(user: User, currency: Currency = "USD", route: Route = "local"):
    marks = None
    if route == "paper":
        broker = paper_for(user["login"])
        if broker:
            with store() as db:
                account = wallet(db, user["id"], "paper", "US")
            if account and account["paper_id"] == broker.account_id:
                try:
                    marks = broker.position_marks()
                except BrokerError:
                    pass
    with store(write=True) as db:
        if route == "local":
            settle_local_limits(db, user["id"])
            pilot_funds.settle(db, now(), user["id"])
            pilot_blocks.expire(db, now(), user["id"])
            pilot_ipo.settle(db, now())
        return snapshot(db, user["id"], route, currency, marks)


@router.put("/watchlist/{market}/{symbol}")
def favorite(user: User, market: Market, symbol: str, payload: Watch):
    find_quote(market, symbol)
    key = (user["id"], market, symbol)
    with store(write=True) as db:
        if payload.enabled:
            pilot_stock_controls.require_watchable(db, market, symbol)
            db.execute("INSERT OR IGNORE INTO pilot_watchlist VALUES (?,?,?)", key)
        else:
            db.execute("DELETE FROM pilot_watchlist WHERE user_id=? AND market=? AND symbol=?", key)
    return {"enabled": payload.enabled}


def existing_order(db, user, request):
    existing = db.execute("SELECT * FROM pilot_orders WHERE id=?", (str(request.id),)).fetchone()
    if not existing:
        return None
    keys = ("market", "route", "symbol", "side", "kind", "quantity", "limit_price")
    if existing["user_id"] != user or existing["archived"] or any(existing[key] != getattr(request, key) for key in keys):
        raise HTTPException(409, "order_conflict")
    funding = db.execute("SELECT quote_id FROM pilot_order_funding WHERE order_id=?", (existing["id"],)).fetchone()
    submitted_quote = str(request.funding_quote_id) if request.funding_quote_id else None
    if (funding["quote_id"] if funding else None) != submitted_quote:
        raise HTTPException(409, "order_conflict")
    return existing


def preflight(user, order):
    broker = paper_for(user["login"]) if order.market == "US" else None
    if not broker:
        raise HTTPException(422, "paper_unavailable")
    with store() as db:
        linked = wallet(db, user["id"], "paper", "US")
    if linked and linked["paper_id"] != broker.account_id:
        raise HTTPException(409, "paper_unready")
    try:
        account = broker.account()
        if not linked and not broker.empty():
            raise HTTPException(409, "paper_not_empty")
    except BrokerError:
        raise HTTPException(503, "paper_unready") from None
    initial = price_units(account.get("cash"))
    if not linked and initial is None:
        raise HTTPException(409, "paper_unready")
    reference = broker.quote(order.symbol, order.side)
    if order.kind == "market" and reference is None:
        raise HTTPException(503, "reference_unavailable")
    return broker, initial, reference


@router.post("/orders/quote")
def quote_buy(payload: Order, user: User):
    if not pilot_fx.enabled():
        raise HTTPException(404, "funding_quote_unavailable")
    if user["role"] != "tester" or payload.route != "local" or payload.side != "buy" or payload.funding_quote_id:
        raise HTTPException(422, "invalid_order")
    with store() as db:
        if existing_order(db, user["id"], payload):
            raise HTTPException(409, "order_conflict")
        pilot_stock_controls.require_new_order(db, user["id"], payload)
    asset = find_quote(payload.market, payload.symbol)
    price = payload.limit_price or match_price(asset, "buy")
    if price is None:
        raise HTTPException(409, "quote_unavailable")
    with store(write=True) as db:
        if existing_order(db, user["id"], payload):
            raise HTTPException(409, "order_conflict")
        pilot_stock_controls.require_new_order(db, user["id"], payload)
        timestamp = now()
        session = pilot_session.active_session(payload.market, timestamp) if pilot_session.enabled() else None
        if (session and (payload.kind == "market" or pilot_session.require_fresh_quotes(payload.market))
                and pilot_session.execution_tick(asset, timestamp, *session) is None):
            raise HTTPException(409, "quote_unavailable")
        if not session and pilot_session.require_fresh_quotes(payload.market) and price is not None and asset.get("stale"):
            raise HTTPException(409, "quote_unavailable")
        return pilot_fx.create_quote(db, user["id"], payload, asset, price, funding_available(db, user["id"]),
                                     timestamp, session_end=session[1] if session else None)


@router.get("/orders/{identifier}/funding")
def funding_details(identifier: UUID, user: User):
    with store() as db:
        order = order_row(db, user["id"], str(identifier), include_archived=True)
        return pilot_fx.order_funding(db, order)


@router.get("/orders/{identifier}/snapshot")
def execution_snapshot(identifier: UUID, user: User):
    with store() as db:
        order = order_row(db, user["id"], str(identifier), include_archived=True)
        return local_order_snapshot(db, order)


@router.get("/orders/history")
def order_history(user: User, route: Route = "local", offset: Annotated[int, Query(ge=0)] = 0):
    with store() as db:
        rows = db.execute("""SELECT * FROM pilot_orders WHERE user_id=? AND route=?
            ORDER BY created DESC, rowid DESC LIMIT 11 OFFSET ?""", (user["id"], route, offset)).fetchall()
    return {"items": [public_order(row) | {"archived": bool(row["archived"])} for row in rows[:10]],
            "next_offset": offset + 10 if len(rows) > 10 else None}


@router.get("/orders/{identifier}")
def order_details(identifier: UUID, user: User):
    with store() as db:
        order = order_row(db, user["id"], str(identifier), include_archived=True)
        receipt = public_order(order) | {"archived": bool(order["archived"])}
        if db.execute("SELECT 1 FROM pilot_delegated_orders WHERE order_id=?", (order["id"],)).fetchone():
            receipt["delegated"] = True
        return receipt


@router.post("/orders")
def submit(payload: Order, user: User):
    if user["role"] != "tester":
        raise HTTPException(403, "invalid_order")
    owner, identifier = user["id"], str(payload.id)
    with store() as db:
        existing = existing_order(db, owner, payload)
        if existing:
            return public_order(existing)
        pilot_stock_controls.require_new_order(db, owner, payload)
    if payload.route == "paper" and stocks_only():
        raise HTTPException(403, "stocks_only")
    asset = find_quote(payload.market, payload.symbol)
    broker, initial, reference = preflight(user, payload) if payload.route == "paper" else (None, None, None)
    with store(write=True) as db:
        existing = existing_order(db, owner, payload)
        if existing:
            return public_order(existing)
        order = create_stock_order(db, owner, payload, asset, now(), broker=broker, initial=initial, reference=reference)
        if payload.route == "local":
            return public_order(order)
    return send_paper(owner, order, broker)


def create_stock_order(db, owner, payload, asset, timestamp, *, broker=None, initial=None, reference=None):
    """Place a validated, new order inside the caller's write transaction."""
    pilot_stock_controls.require_new_order(db, owner, payload)
    identifier = str(payload.id)
    paper = payload.route == "paper"
    quoted = payload.funding_quote_id is not None
    pilot_quote = match_price(asset, payload.side)
    if not paper and pilot_quote is None and payload.kind == "market":
        raise HTTPException(409, "quote_unavailable")
    # Reserve a 5% buffer around a fresh IEX quote for Paper market buys.
    reserved = payload.limit_price or ((reference * 105 + 999999) // 1000000 if paper else pilot_quote)
    session = pilot_session.active_session(payload.market, timestamp) if not paper and pilot_session.enabled() else None
    if session:
        if ((payload.kind == "market" or pilot_session.require_fresh_quotes(payload.market))
                and pilot_session.execution_tick(asset, timestamp, *session) is None):
            raise HTTPException(409, "quote_unavailable")
        settle_local_limits(db, owner, market=payload.market, symbol=payload.symbol, quote=asset, timestamp=timestamp)
    elif not paper and pilot_session.require_fresh_quotes(payload.market) and asset.get("stale"):
        raise HTTPException(409, "quote_unavailable")
    if quoted and not pilot_fx.enabled():
        raise HTTPException(404, "funding_quote_unavailable")
    funding = pilot_fx.checked_quote(db, owner, payload, reserved, funding_available(db, owner), timestamp) if quoted else None
    cash = wallet(db, owner, payload.route, payload.market)
    if paper and not cash:
        try:
            db.execute("INSERT INTO pilot_wallets VALUES (?, 'paper', 'US', ?, ?, ?)",
                       (owner, initial, initial, broker.account_id))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "paper_unready") from None
        cash = wallet(db, owner, "paper", "US")
    if not cash or (paper and cash["paper_id"] != broker.account_id):
        raise HTTPException(409, "paper_unready")
    if payload.side == "buy" and not quoted:
        remaining = cash["cash"] - reserved_cash(db, owner, payload.route, payload.market)
        if payload.quantity * reserved > remaining:
            raise HTTPException(409, "insufficient_cash")
    elif payload.side == "sell" and payload.quantity > available_shares(db, owner, payload.route, payload.market,
                                                                        payload.symbol, timestamp):
        raise HTTPException(409, "insufficient_shares")
    db.execute("""INSERT INTO pilot_orders (id,user_id,route,market,symbol,side,kind,quantity,limit_price,
        reserved_price,reference_price,status,created,updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (identifier, owner, payload.route, payload.market, payload.symbol, payload.side, payload.kind,
                payload.quantity, payload.limit_price, reserved, reference, "submitting" if paper else "pending", timestamp, timestamp))
    order = order_row(db, owner, identifier)
    if paper:
        return order
    if funding:
        pilot_fx.freeze(db, order, *funding)
    if session:
        record_local_order(db, order, asset, session)
        matched = match_with_session(db, order, asset, session, timestamp)
        if payload.kind == "market" and matched < payload.quantity:
            pilot_fx.release(db, order, "market_remainder_cancelled")
            db.execute("UPDATE pilot_orders SET status='cancelled',reason=?,updated=? WHERE id=?",
                       ("market_remainder_cancelled", timestamp, identifier))
    else:
        price = eligible_price(order, asset)
        if price is not None:
            book_local(db, order, price)
    return order_row(db, owner, identifier)


def match_broker(db, user, order):
    broker = paper_for(user["login"])
    balance = wallet(db, user["id"], "paper", order["market"])
    if not broker or not balance or balance["paper_id"] != broker.account_id:
        raise HTTPException(409, "paper_unavailable")
    return broker


@router.post("/orders/{identifier}/sync")
def sync(identifier: UUID, user: User):
    with store() as db:
        order = order_row(db, user["id"], str(identifier))
        if order["route"] != "paper" or order["status"] in TERMINAL:
            return public_order(order)
        broker = match_broker(db, user, order)
    return sync_paper(user["id"], order, broker)


@router.post("/reconcile")
def reconcile(user: User):
    with store() as db:
        orders = db.execute("""SELECT * FROM pilot_orders WHERE user_id=? AND archived=0 AND route='paper'
            AND status IN ('submitting','working','partial','cancel_pending','unconfirmed') ORDER BY updated LIMIT 4""",
                            (user["id"],)).fetchall()
        if not orders:
            return {"orders": []}
        broker = match_broker(db, user, orders[0])
    return {"orders": [sync_paper(user["id"], order, broker) for order in orders]}


@router.post("/orders/{identifier}/cancel")
def cancel(identifier: UUID, user: User):
    owner, identifier = user["id"], str(identifier)
    with store(write=True) as db:
        order = order_row(db, owner, identifier)
        if order["route"] == "local":
            return public_order(cancel_local_order(db, order, now()))
        if order["status"] in ("cancelled", "cancel_pending"):
            return public_order(order)
        if order["status"] in TERMINAL:
            raise HTTPException(409, "already_done")
        broker = match_broker(db, user, order)
    if not order["broker_id"]:
        order = sync_paper(owner, order, broker)
    if order["status"] in TERMINAL:
        return public_order(order) if isinstance(order, sqlite3.Row) else order
    if not order["broker_id"]:
        raise HTTPException(409, "paper_unready")
    try:
        broker.cancel(order["broker_id"])
    except BrokerError:
        with store() as db:
            latest = order_row(db, owner, identifier)
        updated = sync_paper(owner, latest, broker)
        if updated["status"] in TERMINAL:
            return updated
        raise HTTPException(503, "paper_unready") from None
    with store(write=True) as db:
        latest = order_row(db, owner, identifier)
        if latest["status"] in LIVE_STATES:
            db.execute("UPDATE pilot_orders SET status='cancel_pending',updated=? WHERE id=?", (now(), identifier))
        latest = order_row(db, owner, identifier)
    return sync_paper(owner, latest, broker)


@router.get("/admin")
def admin_data(_user: Admin):
    with store() as db:
        users = []
        for row in db.execute("SELECT id, login, created FROM pilot_users WHERE role='tester' ORDER BY id"):
            funds = db.execute("""SELECT market,initial,cash FROM pilot_wallets WHERE user_id=? AND route='local'
                ORDER BY market""", (row["id"],)).fetchall()
            users.append({**dict(row), "paper_configured": paper_for(row["login"]) is not None,
                          "wallets": [dict(fund) for fund in funds]})
        history = db.execute("SELECT * FROM pilot_audit ORDER BY id DESC LIMIT 24").fetchall()
    return {"users": users, "audit": [dict(row) for row in history],
            "routes": {"US": "configured" if any(user["paper_configured"] for user in users) else "not_configured",
                       "RO": "not_configured", "MX": "not_configured"},
            "paper_config_valid": mapping_valid()}


@router.post("/admin/users/{target}/probe")
def probe(target: int, _user: Admin):
    with store() as db:
        row = db.execute("SELECT login FROM pilot_users WHERE id=? AND role='tester'", (target,)).fetchone()
    if not row:
        raise HTTPException(404, "invalid_identity")
    broker = paper_for(row["login"])
    if not broker:
        return {"status": "not_configured"}
    try:
        broker.account()
        return {"status": "connected"}
    except BrokerError:
        return {"status": "unreachable"}


@router.post("/admin/users/{target}/capital")
def adjust_capital(target: int, payload: Capital, user: Admin):
    return apply_capital(target, payload, user)


def apply_capital(target, payload, user, *, operation_id=None, reason=None, seed_login=None):
    from .pilot_review_policy import require_primary

    with store(write=True) as db:
        require_primary(db, user, seed_login=seed_login)
        currency_markets = tuple(MARKETS) if payload.market == "ALL" else (payload.market,)
        if operation_id is not None:
            if not db.execute("SELECT 1 FROM pilot_users WHERE id=? AND role='tester'", (target,)).fetchone():
                raise HTTPException(404, "invalid_identity")
            details = (user["id"], target, payload.action, payload.market, payload.amount, reason)
            prior = db.execute("""SELECT actor, owner, action, market, amount, reason
                                 FROM pilot_capital_operations WHERE id=?""", (operation_id,)).fetchone()
            if prior:
                if tuple(prior) != details:
                    raise HTTPException(409, "capital_conflict")
                return {"ok": True, "operation_id": operation_id}
            db.execute("INSERT INTO pilot_capital_operations VALUES (?,?,?,?,?,?,?,?)",
                       (operation_id, *details, now()))
        pilot_ipo.settle(db, now())
        before = {}
        audit_ids = {}
        if operation_id is not None:
            available = funding_available(db, target)
            for market in currency_markets:
                account = wallet(db, target, "local", market)
                if not account:
                    raise HTTPException(404, "invalid_identity")
                before[market] = (account["initial"], account["cash"], available[MARKETS[market]["currency"]])
        for market in currency_markets:
            account = wallet(db, target, "local", market)
            if not account:
                raise HTTPException(404, "invalid_identity")
            amount = account["initial"] if payload.amount is None else payload.amount
            balance = amount if payload.action == "reset" else account["cash"] + amount - account["initial"]
            if payload.action == "reset":
                currency = MARKETS[market]["currency"]
                funded = db.execute("""SELECT o.* FROM pilot_orders o JOIN pilot_order_funding f ON f.order_id=o.id
                    WHERE o.user_id=? AND o.archived=0 AND o.status IN ('pending','partial') AND
                    (o.market=? OR EXISTS (SELECT 1 FROM pilot_order_funding_legs l WHERE l.order_id=o.id AND l.currency=?))""",
                                    (target, market, currency)).fetchall()
                for order in funded:
                    pilot_fx.release(db, order, "admin_reset", actor=user["id"])
                    db.execute("UPDATE pilot_orders SET status='cancelled',updated=? WHERE id=?", (now(), order["id"]))
                db.execute("""UPDATE pilot_orders SET status='cancelled',updated=?
                    WHERE user_id=? AND market=? AND route='local' AND archived=0 AND status IN ('pending','partial')""",
                           (now(), target, market))
                db.execute("DELETE FROM pilot_positions WHERE user_id=? AND market=? AND route='local'", (target, market))
                db.execute("UPDATE pilot_orders SET archived=1 WHERE user_id=? AND market=? AND route='local'", (target, market))
                pilot_quant.reset(db, target, currency, user["id"])
                pilot_funds.reset(db, target, currency, user["id"], now())
                pilot_blocks.reset(db, target, currency, user["id"], now())
                pilot_ipo.reset(db, target, currency, user["id"], now())
                from .pilot_requests import cancel_withdrawals_for_reset
                cancel_withdrawals_for_reset(db, target, currency, user["id"])
            elif balance < reserved_cash(db, target, "local", market):
                raise HTTPException(409, "insufficient_cash")
            db.execute("UPDATE pilot_wallets SET initial=?,cash=? WHERE user_id=? AND route='local' AND market=?",
                       (amount, balance, target, market))
            audit_ids[market] = db.execute("""INSERT INTO pilot_audit (actor,user_id,action,market,amount,created)
                VALUES (?,?,?,?,?,?)""", (user["id"], target, payload.action, market, amount, now())).lastrowid
        db.execute("DELETE FROM pilot_equity WHERE user_id=? AND route='local'", (target,))
        if operation_id is not None:
            available = funding_available(db, target)
            for market in currency_markets:
                initial, cash, free = before[market]
                current = wallet(db, target, "local", market)
                db.execute("INSERT INTO pilot_capital_audit_details VALUES (?,?,?,?,?,?,?,?)",
                           (audit_ids[market], operation_id, initial, current["initial"], cash, current["cash"],
                            free, available[MARKETS[market]["currency"]]))
            return {"ok": True, "operation_id": operation_id}
    return {"ok": True}
