"""Counters shared by every API process, in Postgres (docs/plan-ui-speed.md, phase 4).

Per-process memory stopped being enough once the API runs in 2 copies: each copy would allow the full
limit. One row per key and fixed window; `until` is when the window ends. A fixed window lets up to twice
the limit through across a window edge, which is fine for abuse limits. Each call uses its own short
transaction, so a count is never lost when the request's own transaction rolls back (a failed login).
The scheduler drops ended windows every 5 minutes.
"""
import time
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    """A small pool of its own: a route that already holds a connection (a login) never waits on the
    main pool for a second one, and a slow counter fails fast instead of holding a request."""
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=2, max_overflow=8,
                         pool_timeout=5)


def _until(window_s: int) -> int:
    return (int(time.time()) // window_s + 1) * window_s


def hit(key: str, limit: int, window_s: int = 60) -> bool:
    """Count one more use. False when this use goes over `limit` in the current window."""
    with get_engine().begin() as c:
        n = c.execute(text(
            "insert into rate_hits (key, until, n) values (:k, :u, 1) "
            "on conflict (key, until) do update set n = rate_hits.n + 1 returning n"),
            {"k": key[:200], "u": _until(window_s)}).scalar_one()
    return n <= limit


def count(key: str, window_s: int) -> int:
    with get_engine().connect() as c:
        return c.execute(text("select n from rate_hits where key = :k and until = :u"),
                         {"k": key[:200], "u": _until(window_s)}).scalar() or 0


def clear(key: str) -> None:
    with get_engine().begin() as c:
        c.execute(text("delete from rate_hits where key = :k"), {"k": key[:200]})


def drop_ended() -> int:
    with get_engine().begin() as c:
        return c.execute(text("delete from rate_hits where until < :now"), {"now": int(time.time())}).rowcount
