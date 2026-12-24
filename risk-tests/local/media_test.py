"""HEIC reading, face check, crop, and exact KB output."""
import io
import time
import numpy as np
import pillow_heif
from PIL import Image
from skimage import data

pillow_heif.register_heif_opener()


def fit_jpeg(img, low_kb, high_kb):
    """Highest JPEG quality inside the KB range, or None."""
    lo, hi, best = 1, 95, None
    while lo <= hi:
        q = (lo + hi) // 2
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, optimize=True)
        if len(buf.getvalue()) <= high_kb * 1024:
            best, lo = (q, buf.getvalue()), q + 1
        else:
            hi = q - 1
    return best if best and len(best[1]) >= low_kb * 1024 else None


# Public-domain NASA test photo that ships with scikit-image. Used for local tests only.
src = Image.fromarray(data.astronaut()).resize((3024, 3024), Image.LANCZOS)
heic = io.BytesIO()
src.save(heic, "HEIF", quality=90)
t = time.perf_counter()
photo = Image.open(io.BytesIO(heic.getvalue())).convert("RGB")
print(f"HEIC {len(heic.getvalue()) // 1024} KB, read {photo.size} in {time.perf_counter() - t:.2f}s")

import mediapipe as mp
from mediapipe.tasks import python as tasks
from mediapipe.tasks.python import vision

detector = vision.FaceDetector.create_from_options(vision.FaceDetectorOptions(
    base_options=tasks.BaseOptions(model_asset_path="/opt/face.tflite")))


def faces(img):
    return detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                                    data=np.ascontiguousarray(np.array(img)))).detections


t = time.perf_counter()
found = faces(photo)
blank = len(faces(Image.new("RGB", (800, 800), "white")))
print(f"faces found={len(found)} in {time.perf_counter() - t:.2f}s; blank image={blank}")

crops = {}
if found:
    b = found[0].bounding_box
    cx, cy = b.origin_x + b.width / 2, b.origin_y + b.height / 2
    h = min(b.height * 1.7, photo.height)
    w = h * 630 / 810
    left = min(max(0, cx - w / 2), photo.width - w)
    top = min(max(0, cy - h * 0.55), photo.height - h)
    crop = photo.crop((round(left), round(top), round(left + w), round(top + h)))
    sized = crop.resize((630, 810), Image.LANCZOS)
    crops = {"india 630x810, 50-100 KB": (sized, 50, 100), "upsc photo 20-200 KB": (sized, 20, 200)}
px = np.full((236, 709, 3), 255, np.uint8)
for x in range(60, 640):
    y = int(118 + 60 * np.sin(x / 23) * np.cos(x / 61))
    px[y - 3:y + 3, x] = 15
crops["signature 709x236, 10-20 KB"] = (Image.fromarray(px), 10, 20)
for name, (img, low, high) in crops.items():
    t = time.perf_counter()
    out = fit_jpeg(img, low, high)
    if not out:
        print(f"{name}: FAIL, no quality fits")
        continue
    again = Image.open(io.BytesIO(out[1]))
    print(f"{name}: {again.size} {again.format} {len(out[1]) / 1024:.1f} KB "
          f"quality={out[0]} in {time.perf_counter() - t:.2f}s")
