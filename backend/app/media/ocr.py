"""OCR behind an interface. RapidOCR on ONNX Runtime, one thread per core (risk-test rule)."""
import os
import threading
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from app.core.config import get_settings


@dataclass
class Line:
    text: str
    score: float
    # The line's four corners (top-left, top-right, bottom-right, bottom-left) in the image read, when the
    # engine gives them. Masking a card number needs them; field reading does not.
    box: tuple[tuple[float, float], ...] | None = None


class OcrEngine(Protocol):
    def read(self, bgr: np.ndarray) -> list[Line]: ...


class RapidOcrEngine:
    def __init__(self, threads: int):
        from rapidocr import RapidOCR

        self._lock = threading.Lock()
        self._ocr = RapidOCR(params={"EngineConfig.onnxruntime.intra_op_num_threads": threads,
                                     "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                                     "Global.log_level": "warning"})

    def read(self, bgr: np.ndarray) -> list[Line]:
        with self._lock:
            r = self._ocr(bgr)
        boxes = r.boxes if r.boxes is not None else [None] * len(r.txts or ())
        return [Line(t, float(s), None if b is None else tuple((float(x), float(y)) for x, y in b))
                for t, s, b in zip(r.txts or (), r.scores or (), boxes, strict=False)]


_engine: OcrEngine | None = None
_init = threading.Lock()


def get_ocr() -> OcrEngine:
    global _engine
    with _init:
        if _engine is None:
            threads = get_settings().ocr_threads or len(os.sched_getaffinity(0))
            _engine = RapidOcrEngine(min(threads, 8))
    return _engine


def set_ocr(e: OcrEngine | None) -> None:
    global _engine
    _engine = e
