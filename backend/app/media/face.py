"""Face detection behind an interface. MediaPipe in the app; tests can swap in a fixed detector."""
import threading
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from app.core.config import get_settings


@dataclass
class Face:
    x: float
    y: float
    w: float
    h: float
    score: float
    right_eye: tuple[float, float] | None = None  # pixels
    left_eye: tuple[float, float] | None = None


class FaceDetector(Protocol):
    def detect(self, rgb: np.ndarray) -> list[Face]: ...


class MediaPipeDetector:
    def __init__(self, model_path: str):
        from mediapipe.tasks import python as tasks
        from mediapipe.tasks.python import vision

        self._lock = threading.Lock()
        self._det = vision.FaceDetector.create_from_options(vision.FaceDetectorOptions(
            base_options=tasks.BaseOptions(model_asset_path=model_path), min_detection_confidence=0.6))

    def detect(self, rgb: np.ndarray) -> list[Face]:
        import mediapipe as mp

        h, w = rgb.shape[:2]
        # BlazeFace short range works best near 128-640 px; detect on a smaller copy, scale back.
        scale = min(1.0, 1024 / max(h, w))
        small = rgb if scale == 1.0 else _resize(rgb, scale)
        with self._lock:
            found = self._det.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                                              data=np.ascontiguousarray(small))).detections
        faces = []
        sh, sw = small.shape[:2]

        def point(k):
            return (k.x * sw / scale, k.y * sh / scale)

        for d in found:
            b = d.bounding_box
            kp = d.keypoints or []

            faces.append(Face(b.origin_x / scale, b.origin_y / scale, b.width / scale, b.height / scale,
                              d.categories[0].score if d.categories else 0.0,
                              point(kp[0]) if len(kp) > 1 else None, point(kp[1]) if len(kp) > 1 else None))
        return faces


def _resize(rgb: np.ndarray, scale: float) -> np.ndarray:
    import cv2

    return cv2.resize(rgb, (round(rgb.shape[1] * scale), round(rgb.shape[0] * scale)),
                      interpolation=cv2.INTER_AREA)


_detector: FaceDetector | None = None
_init_lock = threading.Lock()


def get_detector() -> FaceDetector:
    global _detector
    with _init_lock:
        if _detector is None:
            _detector = MediaPipeDetector(str(get_settings().face_model_path))
    return _detector


def set_detector(d: FaceDetector | None) -> None:
    global _detector
    _detector = d
