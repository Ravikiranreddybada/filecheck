"""Time each step of the work on one file (docs/plan-ui-speed.md, phase 1).

Code at any depth calls `step("decode")` without passing a timer around. Outside `run()` it does nothing,
so tests and the calibrate command pay no cost. Times are milliseconds, summed if a step runs twice.
"""
import contextvars
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

_current: contextvars.ContextVar[dict[str, float] | None] = contextvars.ContextVar("timings", default=None)


_on_step: contextvars.ContextVar[Callable[[str], None] | None] = contextvars.ContextVar("on_step", default=None)


@contextmanager
def run(on_step: Callable[[str], None] | None = None) -> Iterator[dict[str, float]]:
    """Collect the steps run inside this block into the dict it yields.

    on_step(name) is called as each step starts, e.g. to move the customer's live stepper (phase 3).
    """
    ms: dict[str, float] = {}
    token, token2 = _current.set(ms), _on_step.set(on_step)
    try:
        yield ms
    finally:
        _current.reset(token)
        _on_step.reset(token2)


@contextmanager
def step(name: str) -> Iterator[None]:
    ms = _current.get()
    if ms is None:
        yield
        return
    if (cb := _on_step.get()) is not None:
        cb(name)
    t = time.perf_counter()
    try:
        yield
    finally:
        ms[name] = round(ms.get(name, 0.0) + (time.perf_counter() - t) * 1000, 1)


def add(name: str, value_ms: float) -> None:
    """Record a time measured elsewhere, e.g. how long the job waited in the queue."""
    ms = _current.get()
    if ms is not None:
        ms[name] = round(ms.get(name, 0.0) + value_ms, 1)
