from __future__ import annotations

import os
import time
import weakref
from pathlib import Path

from dotenv import load_dotenv
from psycopg_pool import ConnectionPool


load_dotenv()

UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "uploads"))
MAX_UPLOAD_BYTES = int(float(os.getenv("MAX_UPLOAD_MB", "50")) * 1024 * 1024)
JOB_MAX_ATTEMPTS = int(os.getenv("JOB_MAX_ATTEMPTS", "3"))
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
    if origin.strip()
]

_pool: ConnectionPool | None = None

CHECK_IDLE_SECONDS = 30
_last_used: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def _check_if_idle(conn):
    last = _last_used.get(conn)
    if last is not None and time.monotonic() - last < CHECK_IDLE_SECONDS:
        return
    ConnectionPool.check_connection(conn)


def _mark_used(conn):
    _last_used[conn] = time.monotonic()


def open_pool() -> ConnectionPool:
    global _pool

    if _pool is None:
        url = os.getenv("DATABASE_URL")

        if not url:
            raise RuntimeError("DATABASE_URL is not configured.")

        kwargs = {
            "connect_timeout": 15,
            "keepalives": 1, "keepalives_idle": 30,
            "keepalives_interval": 10, "keepalives_count": 3,
        }
        if "sslmode=" not in url:
            kwargs["sslmode"] = "prefer"

        _pool = ConnectionPool(
            url,
            min_size=int(os.getenv("DB_POOL_MIN", "2")),
            max_size=int(os.getenv("DB_POOL_MAX", "10")),
            kwargs=kwargs,
            check=_check_if_idle,
            reset=_mark_used,
            max_idle=300,
            open=False,
            name="document-api",
        )
        _pool.open(wait=True, timeout=30)

    return _pool


def close_pool():
    global _pool

    if _pool is not None:
        _pool.close()
        _pool = None


def get_pool() -> ConnectionPool:
    return _pool or open_pool()


def get_conn():
    with get_pool().connection() as conn:
        yield conn
