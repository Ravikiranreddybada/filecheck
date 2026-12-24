"""Choose the auto-approve limit on the labelled set (plan section 9). Run: python -m app.cli calibrate [--apply]

1. Run every labelled file through the real pipeline and the real verdict (auto.judge_outcome).
2. Split the set in two halves, fixed by position, each with good and bad files.
3. On the tune half, pick the lowest whole-number limit that approves zero bad files.
4. On the report half, count what that limit does. That half is never used to choose.
5. Say how wrong it could still be: the 95% upper bound on the share of bad files approved.
"""
from dataclasses import dataclass
from math import comb

from app.media import pipeline
from app.orders.auto import judge_outcome
from app.samples.labelled import Labelled, build
from app.specs.catalog import SEED

SPEC = "in_passport_photo"


@dataclass
class Row:
    name: str
    good: bool
    problem: str
    hard_ok: bool
    score: float
    tune: bool


@dataclass
class Half:
    good: int
    good_approved: int
    bad: int
    bad_approved: int

    @property
    def bad_upper_95(self) -> float:
        return upper_bound(self.bad_approved, self.bad)


@dataclass
class Result:
    limit: float
    rows: list[Row]
    tune: Half
    report: Half


def upper_bound(errors: int, n: int, confidence: float = 0.95) -> float:
    """Clopper-Pearson upper bound for a share, by bisection on the binomial tail. 0 of 20 gives about 14%."""
    if n == 0 or errors >= n:
        return 1.0

    def tail(p: float) -> float:  # P(X <= errors) for X ~ Binomial(n, p)
        return sum(comb(n, k) * p ** k * (1 - p) ** (n - k) for k in range(errors + 1))

    lo, hi = errors / n, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if tail(mid) > 1 - confidence:
            lo = mid
        else:
            hi = mid
    return hi


def score_set(files: list[Labelled]) -> list[Row]:
    spec = next(s for s in SEED if s["code"] == SPEC)
    rows = []
    for n, f in enumerate(files):
        outcome = pipeline.process(spec["kind"], spec["rules"], f.data, {}, True)
        v = judge_outcome(spec["kind"], spec["rules"], outcome)
        rows.append(Row(f.name, f.good, f.problem, v.hard_ok, v.score, tune=n % 2 == 0))
    return rows


def choose_limit(rows: list[Row]) -> float:
    """The lowest whole number above every bad file that passed the hard checks."""
    worst = max((r.score for r in rows if not r.good and r.hard_ok), default=None)
    return 0.0 if worst is None else float(int(worst) + 1)


def count(rows: list[Row], limit: float) -> Half:
    def approved(r: Row) -> bool:
        return r.hard_ok and r.score >= limit

    return Half(good=sum(r.good for r in rows), good_approved=sum(r.good and approved(r) for r in rows),
                bad=sum(not r.good for r in rows), bad_approved=sum(not r.good and approved(r) for r in rows))


def run(files: list[Labelled] | None = None) -> Result:
    rows = score_set(files if files is not None else build())
    tune = [r for r in rows if r.tune]
    report = [r for r in rows if not r.tune]
    limit = min(choose_limit(tune), 100.0)
    return Result(limit, rows, count(tune, limit), count(report, limit))


def text(r: Result) -> str:
    def line(name: str, h: Half) -> str:
        return (f"{name:<7} good approved {h.good_approved}/{h.good}, bad approved {h.bad_approved}/{h.bad} "
                f"(95% upper bound on bad approved: {h.bad_upper_95:.0%})")

    slipped = sorted({row.problem for row in r.rows if not row.good and row.hard_ok})
    return "\n".join([
        f"limit {r.limit:.0f} (lowest whole number that approves no bad file in the tune half)",
        line("tune", r.tune),
        line("report", r.report),
        "bad files that passed every hard check, so only the score stopped them: " + (", ".join(slipped) or "none"),
    ])
