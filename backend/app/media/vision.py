"""Second opinion from a vision model, for SAMPLE files only (rule R1).

The pipeline calls read_fields() only when the file came from our own sample gallery. A visitor's
file never reaches this module; tests/test_privacy.py checks that.
"""
import json
import logging
from typing import Protocol

from app.core.config import get_settings

log = logging.getLogger("vision")
PROMPT = ("This is a made-up SPECIMEN document. Return JSON with keys name, dob (DD/MM/YYYY) and number, "
          "read from the image. Use an empty string for a field you cannot read. JSON only.")


class VisionProvider(Protocol):
    name: str

    def read_fields(self, jpeg_bytes: bytes) -> dict[str, str] | None: ...


class NoVision:
    name = "none"

    def read_fields(self, jpeg_bytes: bytes) -> dict[str, str] | None:
        return None


class GeminiVision:
    name = "gemini"

    def __init__(self, api_key: str, model: str):
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model = model

    def read_fields(self, jpeg_bytes: bytes) -> dict[str, str] | None:
        from google.genai import types

        try:
            r = self._client.models.generate_content(
                model=self._model,
                contents=[types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"), PROMPT],
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0))
            data = json.loads(r.text or "{}")
            return {k: str(data.get(k, "")) for k in ("name", "dob", "number")}
        except Exception:  # noqa: BLE001 - the vision step is optional
            log.warning("gemini vision failed", exc_info=True)
            return None


_vision: VisionProvider | None = None


def get_vision() -> VisionProvider:
    global _vision
    if _vision is None:
        s = get_settings()
        _vision = GeminiVision(s.gemini_api_key, s.gemini_model) if s.gemini_api_key else NoVision()
    return _vision


def set_vision(v: VisionProvider | None) -> None:
    global _vision
    _vision = v
