import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .pilot import router
from .pilot_data import data, market_refresh
from .pilot_engagement import customer_router as engagement_router, emit_notification
from .pilot_http import harden
from .pilot_loans import customer_router as loans_router
from .pilot_price_alerts import refresh_alerts
from .pilot_requests import customer_router as requests_router
from .pilot_store import initialize, now, store
from .pilot_trades import match_local_books


def refresh_books():
    match_local_books()
    refresh_alerts(emit_notification)
    if os.environ.get("PILOT_REPORT_MARKET_HEALTH") == "1":
        snapshot = data.market_health(now())
        with store(write=True) as db:
            db.executemany("""INSERT INTO pilot_market_health VALUES (?,?,?,?,?,?,?)
                ON CONFLICT(market) DO UPDATE SET source=excluded.source, status=excluded.status,
                quote_at=excluded.quote_at, checked_at=excluded.checked_at,
                last_success_at=excluded.last_success_at, failure=excluded.failure""", snapshot)


@asynccontextmanager
async def lifespan(_app):
    initialize()
    async with market_refresh(refresh_books):
        yield


app = FastAPI(title="Three-market pilot", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8081", "http://127.0.0.1:8081"],
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(router)
app.include_router(engagement_router)
app.include_router(requests_router)
app.include_router(loans_router)
harden(app)


@app.middleware("http")
async def tunnel_scope(request: Request, call_next):
    mode = os.environ.get("PILOT_TUNNEL_MODE")
    path = request.url.path
    if ((mode == "health" and path != "/api/pilot/health")
            or (mode == "invite" and path.startswith("/api/pilot/admin"))):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    return await call_next(request)


@app.get("/api/pilot/health")
def health():
    return {"status": "ok", "mode": "pilot"}
