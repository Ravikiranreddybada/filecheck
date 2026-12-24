"""Time the file check on large phone-size photos (docs/plan-ui-speed.md, §1.2).

    python -m app.cli bench            # 12 MP JPEG and HEIC, 48 MP JPEG
    python -m app.cli bench --quick    # 12 MP JPEG only (used by the test suite)

Each photo is the public-domain sample portrait scaled up, with a little sensor-like noise so the file size
is close to a real camera file. Runs the pipeline the workers run, with the same step timings.
"""
import io
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

from app.media import pipeline, timing

SAMPLE = Path(__file__).resolve().parent.parent / "samples" / "files" / "photo_good.jpg"
CASES = [("12 MP JPEG", 4032, "JPEG"), ("12 MP HEIC", 4032, "HEIF"), ("48 MP JPEG", 6928, "JPEG")]


@dataclass
class Result:
    label: str
    size: tuple[int, int]
    file_mb: float
    total_ms: float
    passed: bool
    steps: dict[str, float] = field(default_factory=dict)


def make_photo(side: int, fmt: str, seed: int = 0) -> bytes:
    import pillow_heif

    pillow_heif.register_heif_opener()
    src = Image.open(SAMPLE).convert("RGB")
    big = src.resize((side, round(side * src.height / src.width)), Image.LANCZOS)
    noise = np.random.default_rng(seed).normal(0, 3, (big.height, big.width, 3))
    big = Image.fromarray(np.clip(np.asarray(big, dtype=np.float32) + noise, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    big.save(buf, fmt, quality=92 if fmt == "JPEG" else 90)
    return buf.getvalue()


def run(quick: bool = False, spec_code: str = "in_passport_photo") -> list[Result]:
    from app.specs.catalog import SEED

    rules = next(s for s in SEED if s["code"] == spec_code)["rules"]
    results = []
    for label, side, fmt in CASES[:1] if quick else CASES:
        data = make_photo(side, fmt)
        pipeline.process("photo", rules, data)  # warm up: the face model loads on first use
        with timing.run() as ms:
            t = time.perf_counter()
            out = pipeline.process("photo", rules, data)
            total = (time.perf_counter() - t) * 1000
        img = Image.open(io.BytesIO(data))
        results.append(Result(label, img.size, round(len(data) / 1e6, 1), round(total, 1),
                              out.input_ok and out.output is not None, dict(ms)))
    return results


def report(results: list[Result]) -> str:
    lines = []
    for r in results:
        steps = " ".join(f"{k} {v:.0f}" for k, v in r.steps.items())
        lines.append(f"{r.label:11} {r.size[0]}x{r.size[1]} {r.file_mb:5.1f} MB  total {r.total_ms:6.0f} ms  "
                     f"{'ok' if r.passed else 'FAILED'}  ({steps} ms)")
    return "\n".join(lines)
