"""One entry point for every file (plan 7.6). Pure: bytes in, Outcome out. No database here."""
from app.core.config import get_settings
from app.media import artwork, document, photo, signature, timing
from app.media.files import BadFile, check_upload, load_image
from app.media.result import Outcome, fail, ok


def process(kind: str, rules: dict, data: bytes, options: dict | None = None, is_sample: bool = False) -> Outcome:
    s = get_settings()
    try:
        file_kind = check_upload(data, rules.get("accept", ["jpeg", "png", "heic"]), s.max_upload_bytes)
        if kind == "document":
            with timing.step("document"):
                return document.process(data, file_kind, rules, options or {}, is_sample, s.max_pixels,
                                        s.decode_max_side)
        with timing.step("decode"):
            # card art has exact pixel rules and a check-only file is delivered as sent: both keep their size
            keep_size = kind == "image" or rules.get("check_only")
            loaded = load_image(data, s.max_pixels, 0 if keep_size else s.decode_max_side)
        if kind == "photo":
            o = photo.process(data, loaded.image, file_kind, rules)
        elif kind == "image":
            with timing.step("artwork"):
                o = artwork.process(data, loaded.image, rules)
        elif kind == "signature":
            with timing.step("signature"):
                o = signature.process(loaded.image, rules)
        else:
            raise ValueError(f"unknown spec kind {kind}")
        o.input_checks.insert(0, ok("file_type", file_kind))
        return o
    except BadFile as e:
        return Outcome(input_checks=[fail("file_type", str(e))])
