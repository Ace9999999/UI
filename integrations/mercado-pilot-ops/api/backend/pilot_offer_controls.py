"""Operations-managed offers and review decisions for the pilot side products."""

import json
from math import gcd
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from . import pilot_block_passwords
from .market import LISTINGS, MARKETS, MARKET_FOR
from .pilot_data import local_market

Kind = Literal["fund", "block", "ipo"]
Currency = Literal["MXN", "USD", "RON"]
OfferID = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
TitleText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Money = Annotated[int, Field(strict=True, ge=1, le=100_000_000)]
Quantity = Annotated[int, Field(strict=True, ge=1, le=10_000)]
CustomerID = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
Timestamp = Annotated[int, Field(strict=True, ge=0, le=253402300799)]
FUND_UNIT_SCALE = 10_000

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_offer_controls (
        kind TEXT NOT NULL CHECK(kind IN ('fund','block','ipo')), id TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('draft','published','paused','withdrawn')),
        opens INTEGER NOT NULL, closes INTEGER NOT NULL CHECK(closes>opens),
        capacity INTEGER NOT NULL CHECK(capacity>0), terms TEXT NOT NULL, customers TEXT NOT NULL,
        actor INTEGER NOT NULL REFERENCES pilot_users(id), created INTEGER NOT NULL, updated INTEGER NOT NULL,
        PRIMARY KEY(kind,id)
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_offer_applications (
        kind TEXT NOT NULL, id TEXT NOT NULL, offer_id TEXT NOT NULL,
        user_id INTEGER NOT NULL REFERENCES pilot_users(id), currency TEXT NOT NULL,
        requested INTEGER NOT NULL CHECK(requested>0), allocated INTEGER NOT NULL DEFAULT 0
            CHECK(allocated>=0 AND allocated<=requested),
        status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected','cancelled')),
        actor INTEGER REFERENCES pilot_users(id), reason TEXT, created INTEGER NOT NULL, updated INTEGER NOT NULL,
        PRIMARY KEY(kind,id), FOREIGN KEY(kind,offer_id) REFERENCES pilot_offer_controls(kind,id)
    )""",
    "CREATE INDEX IF NOT EXISTS pilot_offer_quota ON pilot_offer_applications(kind,offer_id,status)",
    "CREATE INDEX IF NOT EXISTS pilot_offer_customer ON pilot_offer_applications(user_id,kind)",
)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OfferRef(Input):
    id: OfferID


class OfferTitle(Input):
    es: TitleText = Field(alias="es-MX")
    ro: TitleText = Field(alias="ro-RO")


class OfferForm(Input):
    id: OfferID | None = None
    title: OfferTitle
    opens: Timestamp
    closes: Timestamp
    customer_ids: list[CustomerID] = Field(default_factory=list, max_length=500)
    min_vip_level: Annotated[int, Field(strict=True, ge=0, le=9)] = 0

    @model_validator(mode="after")
    def window_and_customers(self):
        if self.closes <= self.opens or len(set(self.customer_ids)) != len(self.customer_ids):
            raise ValueError("Invalid offer window or duplicate customers")
        return self


class FundTier(Input):
    principal: Money
    days: Annotated[int, Field(strict=True, ge=1, le=3650)]
    profit_bps: Annotated[int, Field(strict=True, ge=0, le=10000)]


class FundForm(OfferForm):
    currency: Currency
    nav: Money
    min_amount: Money
    max_amount: Money
    capacity: Annotated[int, Field(strict=True, ge=1, le=1_000_000_000_000)]
    tiers: list[FundTier] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def fund_limits(self):
        if fund_minimum(self.nav, self.min_amount) > min(self.max_amount, self.capacity):
            raise ValueError("Invalid fund limits")
        if any(not self.min_amount <= tier.principal <= min(self.max_amount, self.capacity)
               or tier.principal * FUND_UNIT_SCALE % self.nav for tier in self.tiers):
            raise ValueError("Invalid term fund tier")
        if len({(tier.principal, tier.days, tier.profit_bps) for tier in self.tiers}) != len(self.tiers):
            raise ValueError("Duplicate term fund tier")
        return self


class BlockForm(OfferForm):
    market: Literal["MX", "US", "RO"]
    symbol: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{1,12}$")]
    price: Money
    lot: Quantity
    max_quantity: Quantity
    capacity: Annotated[int, Field(strict=True, ge=1, le=1_000_000_000)]
    holding_days: Annotated[int, Field(strict=True, ge=0, le=3650)] = 0
    reference_price: Money | None = None
    discount_bps: Annotated[int, Field(strict=True, ge=0, lt=10000)] = 0
    participation_password: pilot_block_passwords.ParticipationPassword | None = None

    @model_validator(mode="after")
    def block_limits(self):
        if self.participation_password is not None and len(self.participation_password.get_secret_value().strip()) < 6:
            raise ValueError("Participation password must contain at least six characters")
        if self.lot > min(self.max_quantity, self.capacity) or self.capacity % self.lot:
            raise ValueError("Invalid block limits")
        if self.symbol not in {listing[0] for listing in LISTINGS[self.market]}:
            raise ValueError("Unknown symbol")
        if self.reference_price is None and self.discount_bps:
            raise ValueError("Missing reference price")
        if self.reference_price is not None and self.price != (
            self.reference_price * (10000 - self.discount_bps) + 5000
        ) // 10000:
            raise ValueError("Wrong discounted price")
        return self


class IpoForm(OfferForm):
    currency: Currency
    symbol: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{1,12}$")] | None = None
    price: Money
    max_quantity: Quantity
    supply: Annotated[int, Field(strict=True, ge=1, le=1_000_000_000)]
    allocates: Timestamp

    @model_validator(mode="after")
    def allocation_window(self):
        if self.allocates < self.closes:
            raise ValueError("Invalid allocation date")
        return self


class Review(Input):
    kind: Kind
    id: UUID
    quantity: Quantity | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None


FORMS = {"fund": FundForm, "block": BlockForm, "ipo": IpoForm}
OFFER_ROWS = """SELECT o.*, COALESCE((
        SELECT SUM(CASE WHEN a.status='approved' THEN a.allocated ELSE a.requested END)
        FROM pilot_offer_applications a WHERE a.kind=o.kind AND a.offer_id=o.id
        AND (a.status='approved' OR (a.status='pending' AND o.kind!='ipo'))
    ),0) AS used, (o.kind='block' AND EXISTS (
        SELECT 1 FROM pilot_block_passwords p WHERE p.offer_id=o.id
    )) AS participation_password_required FROM pilot_offer_controls o"""


def fund_minimum(nav, minimum):
    step = nav // gcd(nav, FUND_UNIT_SCALE)
    return ((minimum + step - 1) // step) * step


def validated(form, payload, detail):
    try:
        return form.model_validate(payload)
    except ValidationError as error:
        raise HTTPException(422, detail) from error


def offer_row(db, kind, identifier):
    return db.execute(OFFER_ROWS + " WHERE o.kind=? AND o.id=?", (kind, identifier)).fetchone()


def offer_item(row):
    limit_key = "supply" if row["kind"] == "ipo" else "capacity"
    item = json.loads(row["terms"]) | {
        **{key: row[key] for key in ("kind", "id", "status", "opens", "closes", "actor", "created", "updated")},
        limit_key: row["capacity"], "remaining": row["capacity"] - row["used"],
        "customer_ids": json.loads(row["customers"]),
    }
    if row["kind"] == "block":
        item["participation_password_required"] = bool(row["participation_password_required"])
    return item


def eligible(db, item, user):
    if item["customer_ids"] and user not in item["customer_ids"]:
        return False
    required = item.get("min_vip_level", 0)
    if not required:
        return True
    level = db.execute("SELECT vip_level FROM pilot_customer_controls WHERE user_id=?", (user,)).fetchone()
    return level is not None and level[0] >= required


def customer_offer(db, row, user):
    item = offer_item(row)
    if row["kind"] == "fund":
        minimum = min((tier["principal"] for tier in item.get("tiers", [])),
                      default=fund_minimum(item["nav"], item["min_amount"]))
    else:
        minimum = item.get("lot", 1)
    if item["remaining"] < minimum or not eligible(db, item, user):
        return None
    hidden = {"kind", "status", "actor", "created", "updated", "customer_ids"}
    return {key: value for key, value in item.items() if key not in hidden} | {"open": True, "review_required": True}


def visible_offers(db, kind, user, timestamp):
    rows = db.execute(OFFER_ROWS + """ WHERE o.kind=? AND o.status='published' AND o.opens<=? AND o.closes>?
        ORDER BY o.opens DESC,o.id""", (kind, timestamp, timestamp))
    return [offer for row in rows if (offer := customer_offer(db, row, user)) is not None]


def customer_has_access(db, kind, user, timestamp):
    return bool(visible_offers(db, kind, user, timestamp) or db.execute(
        "SELECT 1 FROM pilot_offer_applications WHERE kind=? AND user_id=? LIMIT 1", (kind, user)
    ).fetchone())


def offer_for_application(db, kind, identifier, user, timestamp, unavailable, closed):
    row = offer_row(db, kind, identifier)
    if row is None:
        return None
    item = offer_item(row)
    if not eligible(db, item, user):
        raise HTTPException(404, unavailable)
    if item["status"] != "published" or not item["opens"] <= timestamp < item["closes"]:
        raise HTTPException(409, closed)
    return item


def add_application(db, kind, identifier, offer, user, requested, timestamp):
    db.execute("""INSERT INTO pilot_offer_applications
        (kind,id,offer_id,user_id,currency,requested,status,created,updated) VALUES (?,?,?,?,?,?,'pending',?,?)""",
               (kind, identifier, offer["id"], user, offer["currency"], requested, timestamp, timestamp))


def application(db, kind, identifier):
    return db.execute("SELECT * FROM pilot_offer_applications WHERE kind=? AND id=?", (kind, identifier)).fetchone()


def reviews_for(db, kind, user):
    return dict(db.execute("SELECT id,status FROM pilot_offer_applications WHERE kind=? AND user_id=?", (kind, user)))


def applied_offer_titles(db, kind, user):
    rows = db.execute("""SELECT DISTINCT o.id,o.terms FROM pilot_offer_applications a
        JOIN pilot_offer_controls o ON o.kind=a.kind AND o.id=a.offer_id
        WHERE a.kind=? AND a.user_id=?""", (kind, user))
    return {row["id"]: json.loads(row["terms"])["title"] for row in rows}


def review_status(db, kind, identifier):
    row = application(db, kind, identifier)
    return row["status"] if row else None


def cancel_review(db, kind, identifier, timestamp, actor=None):
    db.execute("""UPDATE pilot_offer_applications SET status='cancelled',updated=?,actor=?
        WHERE kind=? AND id=? AND status='pending'""", (timestamp, actor, kind, identifier))


def require_cash(db, user, market, amount):
    row = db.execute("SELECT cash FROM pilot_wallets WHERE user_id=? AND route='local' AND market=?",
                     (user, market)).fetchone()
    if row is None or row["cash"] < amount:
        raise HTTPException(409, "insufficient_cash")


def legacy_id_in_use(db, kind, identifier):
    from . import pilot_blocks, pilot_funds

    if kind == "ipo":
        return db.execute("SELECT 1 FROM pilot_ipo_offers WHERE id=?", (identifier,)).fetchone() is not None
    catalog = pilot_funds.CATALOG if kind == "fund" else pilot_blocks.OFFERS
    return identifier in catalog


def save_offer(db, kind, payload, actor, timestamp):
    form = validated(FORMS[kind], payload, "invalid_offer")
    identifier = form.id or str(uuid4())
    row = offer_row(db, kind, identifier)
    if row is None and legacy_id_in_use(db, kind, identifier):
        raise HTTPException(409, "offer_id_in_use")
    if row is not None and row["status"] == "withdrawn":
        raise HTTPException(409, "offer_withdrawn")
    if form.customer_ids:
        placeholders = ",".join("?" for _ in form.customer_ids)
        count = db.execute(f"SELECT COUNT(*) FROM pilot_users WHERE role='tester' AND id IN ({placeholders})",
                           form.customer_ids).fetchone()[0]
        if count != len(form.customer_ids):
            raise HTTPException(422, "invalid_offer_customer")
    terms = form.model_dump(by_alias=True, exclude={"id", "opens", "closes", "customer_ids", "capacity", "supply",
                                                   "participation_password"})
    if kind == "block":
        terms["currency"] = MARKETS[form.market]["currency"]
    if kind == "ipo":
        if form.symbol:
            from .pilot_stock_controls import stocks

            market = MARKET_FOR[form.currency]
            stock = next((item for item in stocks(db, market) if item["symbol"] == form.symbol), None)
            if stock is None or stock["asset_type"] != "stock" or (stock.get("operator_added") and local_market(market)):
                raise HTTPException(422, "ipo_stock_unavailable")
        else:
            terms.pop("symbol")
    capacity = form.supply if kind == "ipo" else form.capacity
    if row is not None:
        if capacity < row["used"]:
            raise HTTPException(409, "offer_capacity_committed")
        previous = json.loads(row["terms"])
        locked = ("currency", "nav", "price", "market", "symbol", "lot")
        changed_terms = any(previous.get(key) != terms.get(key) for key in locked)
        changed_terms |= any(previous.get(key, default) != terms.get(key, default)
                             for key, default in (("holding_days", 0), ("reference_price", None), ("discount_bps", 0)))
        changed_tiers = previous.get("tiers", []) != terms.get("tiers", [])
        if (changed_terms or changed_tiers) and db.execute(
            "SELECT 1 FROM pilot_offer_applications WHERE kind=? AND offer_id=? LIMIT 1", (kind, identifier)
        ).fetchone():
            raise HTTPException(409, "offer_terms_committed")
    db.execute("""INSERT INTO pilot_offer_controls
        (kind,id,status,opens,closes,capacity,terms,customers,actor,created,updated) VALUES (?,?, 'draft',?,?,?,?,?,?,?,?)
        ON CONFLICT(kind,id) DO UPDATE SET opens=excluded.opens,closes=excluded.closes,capacity=excluded.capacity,
        terms=excluded.terms,customers=excluded.customers,actor=excluded.actor,updated=excluded.updated""",
               (kind, identifier, form.opens, form.closes, capacity, json.dumps(terms),
                json.dumps(sorted(form.customer_ids)), actor, timestamp, timestamp))
    if kind == "block" and "participation_password" in form.model_fields_set:
        pilot_block_passwords.save(db, identifier, form.participation_password)
    if kind == "ipo":
        db.execute("""INSERT INTO pilot_ipo_offers
            (id,title_es,title_ro,currency,price,supply,max_quantity,opens,closes,allocates)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET title_es=excluded.title_es,title_ro=excluded.title_ro,
            currency=excluded.currency,price=excluded.price,supply=excluded.supply,max_quantity=excluded.max_quantity,
            opens=excluded.opens,closes=excluded.closes,allocates=excluded.allocates""",
                   (identifier, form.title.es, form.title.ro, form.currency, form.price,
                    form.supply, form.max_quantity, form.opens, form.closes, form.allocates))
    return offer_item(offer_row(db, kind, identifier))


def change_offer(db, kind, action, payload, actor, timestamp):
    identifier = validated(OfferRef, payload, "invalid_offer").id
    row = offer_row(db, kind, identifier)
    if row is None:
        raise HTTPException(404, "offer_not_found")
    target, allowed = {
        "publish": ("published", {"draft", "paused"}),
        "pause": ("paused", {"published"}),
        "withdraw": ("withdrawn", {"draft", "published", "paused"}),
    }[action]
    if row["status"] == target:
        return offer_item(row)
    if row["status"] not in allowed:
        raise HTTPException(409, "invalid_offer_status")
    if action == "publish" and row["closes"] <= timestamp:
        raise HTTPException(409, "offer_window_closed")
    db.execute("UPDATE pilot_offer_controls SET status=?,actor=?,updated=? WHERE kind=? AND id=?",
               (target, actor, timestamp, kind, identifier))
    return offer_item(offer_row(db, kind, identifier))


def review_application(db, action, payload, actor, timestamp):
    from . import pilot_blocks, pilot_funds, pilot_ipo

    review = validated(Review, payload, "invalid_offer_review")
    identifier = str(review.id)
    row = application(db, review.kind, identifier)
    if row is None:
        raise HTTPException(404, "offer_application_not_found")
    approved = action == "approve"
    if (review.quantity is not None) != (approved and review.kind == "ipo"):
        raise HTTPException(422, "invalid_offer_allocation")
    allocated = (review.quantity or row["requested"]) if approved else 0
    target = "approved" if approved else "rejected"
    if row["status"] == target and row["allocated"] == allocated:
        return dict(row)
    if row["status"] != "pending":
        raise HTTPException(409, "offer_application_closed")
    if review.kind == "ipo" and approved:
        offer = offer_item(offer_row(db, "ipo", row["offer_id"]))
        if timestamp < offer["allocates"]:
            raise HTTPException(409, "ipo_allocation_not_open")
        if allocated > row["requested"] or allocated > offer["remaining"]:
            raise HTTPException(409, "offer_capacity_exceeded")
    process = {"fund": pilot_funds.review, "block": pilot_blocks.review, "ipo": pilot_ipo.review}[review.kind]
    process(db, identifier, approved, allocated, actor, timestamp)
    db.execute("""UPDATE pilot_offer_applications SET status=?,allocated=?,actor=?,reason=?,updated=?
        WHERE kind=? AND id=?""", (target, allocated, actor, review.reason, timestamp, review.kind, identifier))
    return dict(application(db, review.kind, identifier))


def operations_list(db, kind, *, owner=None, offset=0):
    if kind == "applications":
        sql = "SELECT * FROM pilot_offer_applications"
        args = ()
        if owner is not None:
            sql += " WHERE user_id=?"
            args = (owner,)
        return [dict(row) for row in db.execute(sql + " ORDER BY created DESC,rowid DESC LIMIT 100 OFFSET ?",
                                               (*args, offset))]
    if kind in FORMS:
        return [offer_item(row) for row in db.execute(OFFER_ROWS + """ WHERE o.kind=?
            ORDER BY o.created DESC,o.id LIMIT 100 OFFSET ?""", (kind, offset))]
    raise HTTPException(404, "offer_kind_not_found")


def operations_apply(db, kind, action, payload, actor, timestamp):
    if db.execute("SELECT 1 FROM pilot_users WHERE id=? AND role='admin'", (actor,)).fetchone() is None:
        raise HTTPException(403, "admin_required")
    if kind == "applications" and action in {"approve", "reject"}:
        return review_application(db, action, payload, actor, timestamp)
    if kind in FORMS:
        if action == "save":
            return save_offer(db, kind, payload, actor, timestamp)
        if action in {"publish", "pause", "withdraw"}:
            return change_offer(db, kind, action, payload, actor, timestamp)
    raise HTTPException(422, "invalid_offer_action")
