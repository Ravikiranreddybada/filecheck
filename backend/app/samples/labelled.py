"""The labelled set for auto-approve (plan section 9): 100 made-up photos, 60 good and 40 bad.

Every file is the public-domain sample portrait (app.samples.make_samples) with one change we control.
The label comes from how the file was made, never from our own checks, so the checks can be measured
against it. Nothing here is a real person, and the set is built in memory: it is not saved or shipped.

Good: small tilt, light softness, a little noise or tint. A careful person would accept these.
Bad:  each one has a single problem that a careful person would send back. Some fail a hard check;
      the rest pass every hard check, and only the score can stop them. Those are the ones that matter.
"""
import random
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageFilter

from app.samples.make_samples import astronaut_on_white, jpg


@dataclass
class Labelled:
    name: str
    good: bool
    problem: str  # "" for good files
    data: bytes


def _vary(base: Image.Image, tilt: float, blur: float, noise: float, grey: float, seed: int) -> Image.Image:
    img = base.rotate(tilt, resample=Image.BICUBIC, fillcolor=(252, 252, 252)) if tilt else base
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    a = np.asarray(img).astype(np.float32)
    if grey:  # darken only the light background, as a grey wall would
        a = np.where(a.mean(axis=2, keepdims=True) > 240, a - grey, a)
    if noise:  # grain from a dark room or a cheap camera
        a += np.random.default_rng(seed).normal(0, noise, a.shape)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


BAD_KINDS = {
    "soft": lambda r: {"blur": r.uniform(1.6, 2.3)},
    "grainy": lambda r: {"noise": r.uniform(14, 22)},
    "grey_wall": lambda r: {"grey": r.uniform(45, 70)},
    # The portrait already leans about 2.7 degrees. Turning it the other way (positive here) cancels part of
    # that, and leaves a head that is still within the 8 degree rule, so "tilted" turns it further the same way.
    "tilted": lambda r: {"tilt": -r.uniform(6.5, 9)},
}


def build(seed: int = 2026) -> list[Labelled]:
    r = random.Random(seed)
    base = astronaut_on_white(6)
    out: list[Labelled] = []
    for n in range(60):
        p = {"tilt": r.uniform(-3, 3), "blur": r.uniform(0, 1.0), "noise": r.uniform(0, 4), "grey": r.uniform(0, 12)}
        out.append(Labelled(f"good_{n:02d}", True, "", jpg(_vary(base, **p, seed=n))))
    kinds = list(BAD_KINDS)
    for n in range(40):
        kind = kinds[n % len(kinds)]
        p = {"tilt": r.uniform(-1.5, 1.5), "blur": r.uniform(0, 0.5), "noise": r.uniform(0, 2), "grey": 0.0}
        p |= BAD_KINDS[kind](r)
        out.append(Labelled(f"bad_{kind}_{n:02d}", False, kind, jpg(_vary(base, **p, seed=100 + n))))
    return out
