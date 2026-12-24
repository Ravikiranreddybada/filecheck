"""One place for 'now', so tests can move time (plan: tests with a fake clock)."""
from datetime import UTC, datetime

_frozen: datetime | None = None


def now() -> datetime:
    return _frozen or datetime.now(UTC)


def freeze(at: datetime | None) -> None:
    """Tests only. Pass None to use the real clock again."""
    global _frozen
    _frozen = at
