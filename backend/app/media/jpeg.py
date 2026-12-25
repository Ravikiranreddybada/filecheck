"""Exact KB output: the highest JPEG quality that fits the range, and a watermarked preview."""
import io

from PIL import Image, ImageDraw, ImageFont


def encode(img: Image.Image, quality: int, subsampling: int = 2) -> bytes:
    buf = io.BytesIO()
    # No exif= argument: the output carries no hidden data (location, camera, time).
    img.save(buf, "JPEG", quality=quality, optimize=True, subsampling=subsampling)
    return buf.getvalue()


def fit_jpeg(img: Image.Image, min_kb: float, max_kb: float, min_quality: int = 5) -> bytes | None:
    """Highest quality inside [min_kb, max_kb], never under min_quality. None when no setting fits.

    If even the best quality is under the minimum, try 4:4:4 colour (bigger files). We never add
    fake bytes to reach a minimum; the item goes to staff instead (plan 7.6).
    """
    lo_b, hi_b = min_kb * 1024, max_kb * 1024
    for subsampling in (2, 0):
        lo, hi, best = min_quality, 95, None
        while lo <= hi:
            q = (lo + hi) // 2
            data = encode(img, q, subsampling)
            if len(data) <= hi_b:
                best, lo = data, q + 1
            else:
                hi = q - 1
        if best is not None and len(best) >= lo_b:
            return best
        if best is None:  # even the lowest allowed quality is too big: more subsampling cannot help
            return None
    return None


def _font(size: int) -> ImageFont.ImageFont:
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def preview(img: Image.Image, max_side: int = 360) -> bytes:
    """Small, low-quality copy with a repeated PREVIEW mark, safe to show before payment."""
    small = img.copy().convert("RGB")
    small.thumbnail((max_side, max_side))
    layer = Image.new("RGBA", (small.width * 2, small.height * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    font = _font(max(12, small.width // 12))
    step = max(40, small.width // 4)
    for y in range(0, layer.height, step):
        for x in range(0, layer.width, step * 3):
            draw.text((x + (y // step % 2) * step, y), "PREVIEW", font=font, fill=(255, 0, 0, 90))
    layer = layer.rotate(30, resample=Image.BICUBIC)
    left, top = (layer.width - small.width) // 2, (layer.height - small.height) // 2
    layer = layer.crop((left, top, left + small.width, top + small.height))
    out = Image.alpha_composite(small.convert("RGBA"), layer).convert("RGB")
    return encode(out, 60)
