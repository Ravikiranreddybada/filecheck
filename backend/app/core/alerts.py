"""Alerts: saved in the database, then sent to Telegram (or the log). One open alert per key."""
import logging
from typing import Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.models import Alert

log = logging.getLogger("alerts")


class Notifier(Protocol):
    def send(self, text: str) -> None: ...


class LogNotifier:
    def __init__(self):
        self.sent: list[str] = []

    def send(self, text: str) -> None:
        self.sent.append(text)
        log.warning("ALERT %s", text)


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str):
        self.url = f"https://api.telegram.org/bot{token}/sendMessage"
        self.chat_id = chat_id

    def send(self, text: str) -> None:
        r = httpx.post(self.url, json={"chat_id": self.chat_id, "text": text}, timeout=10)
        r.raise_for_status()


_notifier: Notifier | None = None


def get_notifier() -> Notifier:
    global _notifier
    if _notifier is None:
        s = get_settings()
        _notifier = (TelegramNotifier(s.telegram_bot_token, s.telegram_chat_id)
                     if s.alert_provider == "telegram" else LogNotifier())
    return _notifier


def set_notifier(n: Notifier | None) -> None:
    global _notifier
    _notifier = n


def raise_alert(db: Session, type_: str, key: str, message: str, order_id: str | None = None) -> Alert | None:
    """Save an alert unless the same key is already open. Sending happens in send_pending()."""
    open_ = db.scalar(select(Alert).where(Alert.key == key, Alert.solved_at.is_(None)))
    if open_:
        return None
    a = Alert(type=type_, key=key, message=message, order_id=order_id)
    db.add(a)
    db.flush()
    return a


def raise_alert_now(type_: str, key: str, message: str, order_id: str | None = None) -> None:
    """Save an alert in its own transaction. Use it just before refusing a request, whose rollback would drop it."""
    from app.core.db import session_scope

    with session_scope() as own:
        raise_alert(own, type_, key, message, order_id)


def solve(db: Session, key: str) -> None:
    for a in db.scalars(select(Alert).where(Alert.key == key, Alert.solved_at.is_(None))):
        a.solved_at = clock.now()


def send_pending(db: Session) -> int:
    """Send unsent alerts. A failed send stays unsent and is tried on the next run."""
    count = 0
    for a in db.scalars(select(Alert).where(Alert.sent.is_(False)).order_by(Alert.first_seen).limit(50)):
        try:
            get_notifier().send(f"[{a.type}] {a.message}")
        except Exception:  # noqa: BLE001 - try again next minute
            log.exception("alert send failed")
            break
        a.sent = True
        count += 1
    return count
