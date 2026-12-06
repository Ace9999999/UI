"""What the operations console adds: account closure, product records and published articles."""

from datetime import date as Day
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, StringConstraints, model_validator

from . import pilot_blocks, pilot_funds, pilot_ipo, pilot_quant
from .pilot_store import now

LANGUAGES = ("es", "ro", "zh")
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
# Three languages of this length still fit the 16 KB request limit.
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]


class Text(BaseModel):
    title: Title
    body: Body


class Article(BaseModel):
    kind: Literal["news", "guide"]
    market: Literal["MX", "RO", "US"] | None = None
    date: Day
    source: Short = ""
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    es: Text
    ro: Text
    zh: Text

    @model_validator(mode="after")
    def sourced(self):
        link = urlsplit(self.url)
        if self.url and (link.scheme != "https" or not link.netloc):
            raise ValueError("The source link must be an https address")
        if self.kind == "news" and not (self.source and self.url):
            raise ValueError("News needs a named source and its link")
        return self


def disable(db, owner, actor, reason):
    db.execute("""INSERT INTO pilot_disabled_accounts VALUES (?,?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET actor=excluded.actor, reason=excluded.reason, created=excluded.created""",
               (owner, actor, reason, now()))


def product_records(db, owner):
    """Everything the customer did in the side products. Reading never settles or changes anything."""
    titles = dict(db.execute("SELECT id, title_es FROM pilot_ipo_offers"))
    funds = pilot_funds.subscriptions(db, owner, limit=100)
    blocks = db.execute("SELECT * FROM pilot_block_orders WHERE user_id=? ORDER BY rowid DESC LIMIT 100", (owner,))
    ipo = db.execute("SELECT * FROM pilot_ipo_subscriptions WHERE user_id=? ORDER BY rowid DESC LIMIT 100", (owner,))
    return {"quant": pilot_quant.quant_state(db, owner),
            "funds": [pilot_funds.public(row) for row in funds],
            "blocks": [pilot_blocks.public(row) for row in blocks],
            "ipo": [pilot_ipo.public(row) | {"title": titles.get(row["offer_id"], row["offer_id"])} for row in ipo]}


def public_article(row):
    return {"id": row["id"], "kind": row["kind"], "market": row["market"], "date": row["day"],
            "source": row["source"], "url": row["url"],
            **{language: [row[f"title_{language}"], row[f"body_{language}"]] for language in LANGUAGES}}


def published(db):
    return [public_article(row) for row in db.execute(
        "SELECT * FROM pilot_content WHERE status='published' ORDER BY day DESC, created DESC LIMIT 50")]


def every_article(db):
    return [public_article(row) | {"status": row["status"], "updated": row["updated"], "editor": row["editor"]}
            for row in db.execute("""SELECT c.*, u.login AS editor FROM pilot_content c
                JOIN pilot_users u ON u.id=c.actor ORDER BY c.updated DESC, c.id LIMIT 100""")]


def values(article, actor):
    return (article.kind, article.market, article.date.isoformat(), article.source, article.url,
            *(part for language in LANGUAGES for part in
              (getattr(article, language).title, getattr(article, language).body)), now(), actor)


def create_article(db, article, actor):
    identifier = str(uuid4())
    db.execute("""INSERT INTO pilot_content (kind,market,day,source,url,title_es,body_es,title_ro,body_ro,
        title_zh,body_zh,updated,actor,id,created,status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'draft')""",
               (*values(article, actor), identifier, now()))
    return identifier


def change(db, sql, parameters):
    if not db.execute(sql, parameters).rowcount:
        raise HTTPException(404, "article_not_found")


def edit_article(db, identifier, article, actor):
    change(db, """UPDATE pilot_content SET kind=?,market=?,day=?,source=?,url=?,title_es=?,body_es=?,title_ro=?,
        body_ro=?,title_zh=?,body_zh=?,updated=?,actor=? WHERE id=?""", (*values(article, actor), identifier))


def set_status(db, identifier, status, actor):
    change(db, "UPDATE pilot_content SET status=?, updated=?, actor=? WHERE id=?", (status, now(), actor, identifier))
