"""Live order updates over Postgres LISTEN/NOTIFY (docs/plan-ui-speed.md, phase 3).

- `announce(db, order_id)` inside a transaction: Postgres sends it only when that transaction commits, so a
  browser never hears about a change it can't read yet. Called on every state change (app/orders/states.py).
- `progress(order_id, item_id, step)` from a worker, at once, outside any transaction: the step the file
  check is on, so the customer's stepper moves with the real work.
- `Broker`: one LISTEN connection per API process, shared by every open page (an SSE stream each). Pages
  never hold a database connection of their own.

Messages are small JSON: {"o": order_id, "i": item_id, "s": step}. They carry ids only, never file data or
personal fields; the page fetches the order again with its token.
"""
import asyncio
import json
import logging
from collections import defaultdict

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_engine

log = logging.getLogger("events")
CHANNEL = "fc_orders"


def _payload(order_id: str, item_id: str | None = None, step: str | None = None) -> str:
    msg = {"o": order_id}
    if item_id:
        msg["i"] = item_id
    if step:
        msg["s"] = step
    return json.dumps(msg, separators=(",", ":"))


def announce(db: Session, order_id: str, item_id: str | None = None) -> None:
    db.execute(text("select pg_notify(:c, :p)"), {"c": CHANNEL, "p": _payload(order_id, item_id)})


def progress(order_id: str, item_id: str, step: str) -> None:
    """Best effort: a lost step message only makes the stepper jump; the order change still arrives."""
    try:
        with get_engine().connect() as c:
            c.execute(text("select pg_notify(:c, :p)"), {"c": CHANNEL, "p": _payload(order_id, item_id, step)})
            c.commit()
    except Exception:  # noqa: BLE001
        log.warning("step message not sent", exc_info=True)


def _psycopg_url() -> str:
    return get_settings().database_url.replace("postgresql+psycopg://", "postgresql://", 1)


class Broker:
    """Fans NOTIFY messages out to the open streams of one event loop."""

    def __init__(self) -> None:
        self.subs: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self.ready = asyncio.Event()
        self.task: asyncio.Task | None = None

    async def subscribe(self, order_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self.subs[order_id].add(q)
        if self.task is None or self.task.done():
            self.ready.clear()
            self.task = asyncio.create_task(self._listen())
        try:  # so a change right after the page connects is not missed
            await asyncio.wait_for(self.ready.wait(), 5)
        except TimeoutError:
            log.warning("event listener not ready after 5 s; the page falls back to polling")
        return q

    def unsubscribe(self, order_id: str, q: asyncio.Queue) -> None:
        self.subs[order_id].discard(q)
        if not self.subs[order_id]:
            del self.subs[order_id]

    def _fan(self, raw: str) -> None:
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        for q in list(self.subs.get(msg.get("o", ""), ())):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:  # a stuck page: drop, it fetches the whole order on the next message
                pass

    async def _listen(self) -> None:
        import psycopg

        while self.subs:
            try:
                async with await psycopg.AsyncConnection.connect(_psycopg_url(), autocommit=True) as conn:
                    await conn.execute(f"LISTEN {CHANNEL}")
                    self.ready.set()
                    async for n in conn.notifies():
                        self._fan(n.payload)
                        if not self.subs:
                            return
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - database restart: wait, connect again
                self.ready.clear()
                log.warning("event listener lost its connection; retrying", exc_info=True)
                await asyncio.sleep(1)


_brokers: dict[int, Broker] = {}


def broker() -> Broker:
    """The broker of the running event loop (tests start a new loop per client)."""
    loop = asyncio.get_running_loop()
    b = _brokers.get(id(loop))
    if b is None:
        _brokers.clear()  # an old loop's broker is dead with its loop
        b = _brokers[id(loop)] = Broker()
    return b
