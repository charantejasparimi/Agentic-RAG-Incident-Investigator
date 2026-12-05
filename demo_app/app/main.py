"""orders-api: a tiny service used to inject realistic deploy/runtime failures."""
import logging
import time
from pathlib import Path

import psycopg
import redis
from fastapi import FastAPI, Request
from prometheus_client import Histogram, make_asgi_app

from app import reports, settings
from app.pricing import order_total

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("app.http")
LAT = Histogram("http_request_duration_seconds", "request latency", ["route", "service"])
_leak: list[bytes] = []

if settings.STARTUP_SLEEP:
    logging.getLogger("app.cache").info("warming product cache (approx %ss)...", settings.STARTUP_SLEEP)
    time.sleep(settings.STARTUP_SLEEP)


def migrate() -> None:
    with psycopg.connect(settings.DATABASE_URL) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations(name text primary key)")
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        for f in sorted(Path(__file__).resolve().parent.parent.joinpath("migrations").glob("*.sql")):
            if f.name not in done:
                logging.getLogger("app.migrate").info("Running migration %s", f.name)
                conn.execute(f.read_text())
                conn.execute("INSERT INTO schema_migrations VALUES (%s)", (f.name,))


migrate()
cache = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=2)
app = FastAPI()
app.mount("/metrics", make_asgi_app())


@app.middleware("http")
async def timing(request: Request, call_next):
    t0 = time.time()
    resp = await call_next(request)
    ms = (time.time() - t0) * 1000
    LAT.labels(request.url.path, "orders-api").observe(ms / 1000)
    if ms > 1000:
        log.warning("slow request %s %s took %dms", request.method, request.url.path, int(ms))
    else:
        log.info("%s %s %s %dms", request.method, request.url.path, resp.status_code, int(ms))
    return resp


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/orders")
def orders():
    if settings.SLOW_MS:
        time.sleep(settings.SLOW_MS / 1000)  # "enrichment call per order"
    if settings.LEAK_MB:
        _leak.append(b"x" * settings.LEAK_MB * 1024 * 1024)
    with psycopg.connect(settings.DATABASE_URL) as conn:
        rows = conn.execute("SELECT id, total FROM orders ORDER BY id DESC LIMIT 50").fetchall()
    data = [{"id": r[0], "total": float(r[1])} for r in rows]
    cache.set("orders:last_count", len(data))
    return {"orders": data, "summary": reports.monthly_summary(data), "example_total": order_total([50, 50], 0.0)}
