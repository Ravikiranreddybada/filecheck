"""Read uploads safely: real type from the bytes, size and pixel limits, HEIC, rotation, sRGB."""
import io
from dataclasses import dataclass

import pillow_heif
from PIL import Image, ImageCms, ImageOps

pillow_heif.register_heif_opener()
Image.MAX_IMAGE_PIXELS = None  # we check the pixel count ourselves before decoding


class BadFile(Exception):
    """A file we refuse. The message is safe to show the customer."""


MIME = {"jpeg": "image/jpeg", "png": "image/png", "heic": "image/heic", "webp": "image/webp",
        "pdf": "application/pdf"}


def sniff(data: bytes) -> str | None:
    """The real type from the first bytes. The file name and the browser's type are ignored."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1"):
        return "heic"
    return None


@dataclass
class Loaded:
    image: Image.Image  # RGB, upright, sRGB
    kind: str
    had_rotation: bool


def check_upload(data: bytes, accept: list[str], max_bytes: int, max_pixels: int | None = None) -> str:
    """Fast checks that run in the request: size, real type, and for images a readable header.

    A fake JPEG (right first bytes, wrong body) and a too-large image are refused here, before any job runs.
    """
    if len(data) == 0:
        raise BadFile("The file is empty.")
    if len(data) > max_bytes:
        raise BadFile(f"The file is too big. The limit is {max_bytes // (1024 * 1024)} MB.")
    kind = sniff(data)
    if kind is None:
        raise BadFile("This file type is not supported. Use JPG, PNG, HEIC, or PDF.")
    if kind not in accept:
        allowed = ", ".join(a.upper() for a in accept)
        raise BadFile(f"This spec takes {allowed} files.")
    if kind != "pdf":
        try:
            with Image.open(io.BytesIO(data)) as img:  # reads the header only, no pixel decode
                w, h = img.size
                if kind in ("jpeg", "png"):
                    img.verify()
        except Exception as e:
            raise BadFile("The image could not be read. It may be damaged.") from e
        if max_pixels and w * h > max_pixels:
            raise BadFile(f"The image is too large ({w}x{h}). The limit is {max_pixels // 1_000_000} megapixels.")
    return kind


def load_image(data: bytes, max_pixels: int, max_side: int = 0) -> Loaded:
    kind = sniff(data)
    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > max_pixels:
            raise BadFile(f"The image is too large ({img.width}x{img.height}). The limit is "
                          f"{max_pixels // 1_000_000} megapixels.")
        if max_side and max(img.size) > max_side:
            if img.mode == "P":  # a palette image can't be resampled smoothly
                img = img.convert("RGBA")
            img.thumbnail((max_side, max_side), Image.LANCZOS)  # a JPEG is decoded at reduced size: less memory
        img.load()
    except BadFile:
        raise
    except Exception as e:
        raise BadFile("The image could not be read. It may be damaged.") from e
    orientation = img.getexif().get(0x0112, 1)
    img = ImageOps.exif_transpose(img)
    icc = img.info.get("icc_profile")
    if icc:
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            img = ImageCms.profileToProfile(img.convert("RGB"), src, ImageCms.createProfile("sRGB"),
                                            outputMode="RGB")
        except Exception:  # noqa: BLE001, S110 - a broken profile: treat the pixels as sRGB
            pass
    if img.mode in ("RGBA", "P", "LA", "PA"):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, "white")
        bg.paste(rgba, mask=rgba.split()[3])
        img = bg
    return Loaded(img.convert("RGB"), kind or "", orientation not in (1, None))


def strip_jpeg_metadata(data: bytes) -> bytes:
    """Remove APP1, APP3-APP15 and COM segments (EXIF, GPS, XMP) without touching the pixels.

    Keeps APP0 (JFIF) and APP2 (ICC colour profile). Used where the spec forbids any change (UK).
    """
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    out = bytearray(b"\xff\xd8")
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            raise ValueError("bad JPEG marker")
        marker = data[i + 1]
        if marker == 0xDA:  # start of scan: the rest is image data
            out += data[i:]
            return bytes(out)
        length = int.from_bytes(data[i + 2:i + 4], "big")
        drop = (0xE1 <= marker <= 0xEF and marker != 0xE2) or marker == 0xFE
        if not drop:
            out += data[i:i + 2 + length]
        i += 2 + length
    raise ValueError("JPEG has no image data")


def has_exif(data: bytes) -> bool:
    try:
        return len(Image.open(io.BytesIO(data)).getexif()) > 0
    except Exception:  # noqa: BLE001
        return False
