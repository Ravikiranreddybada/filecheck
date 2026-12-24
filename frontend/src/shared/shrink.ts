/**
 * Make a big phone photo smaller before upload (docs/plan-ui-speed.md, phase 2).
 *
 * A 10 MB phone photo takes 8 s or more to send on 4G; the server check takes about 2 s. So we decode
 * the photo in the browser, scale it to at most MAX_SIDE px on the long side and send a JPEG.
 *
 * Rules:
 * - Never for check-only specs (UK): they must get the original file. The server allows HEIC to JPEG only.
 * - Never for PDFs, and never for files already under SKIP_BELOW_BYTES (no second round of compression).
 * - If the browser can't decode the file (HEIC on Chrome or Android), send the original. The server decodes it.
 * - Use the result only when it is smaller than the original.
 * - Canvas output has no EXIF, so GPS and camera data never leave the phone. Rotation is applied first.
 */

export const MAX_SIDE = 3200; // keeps enough pixels for the head-size rule (head 80% of 810 px needs 650 px)
export const SKIP_BELOW_BYTES = 1_500_000;
export const QUALITY = 0.92;

export type ShrinkSpec = { kind: string; check_only?: boolean };
export type ShrinkPlan = { shrink: false; why: string } | { shrink: true };

export function shrinkPlan(file: { type: string; size: number; name: string }, spec: ShrinkSpec): ShrinkPlan {
  if (spec.check_only) return { shrink: false, why: "check-only spec: the original must be sent" };
  const name = file.name.toLowerCase();
  if (file.type === "application/pdf" || name.endsWith(".pdf")) return { shrink: false, why: "pdf" };
  const image = file.type.startsWith("image/") || /\.(jpe?g|png|webp|heic|heif)$/.test(name);
  if (!image) return { shrink: false, why: "not an image" };
  if (file.size < SKIP_BELOW_BYTES) return { shrink: false, why: "already small" };
  return { shrink: true };
}

/** The new size, keeping the shape. Never enlarges. */
export function fitSize(w: number, h: number, maxSide = MAX_SIDE): { w: number; h: number } {
  const scale = Math.min(1, maxSide / Math.max(w, h));
  return { w: Math.max(1, Math.round(w * scale)), h: Math.max(1, Math.round(h * scale)) };
}

export type Shrunk = { file: File; shrunk: boolean; why: string; ms: number };

/** The file to upload: a smaller JPEG when that is safe and smaller, else the original. Never throws. */
export async function shrinkImage(file: File, spec: ShrinkSpec): Promise<Shrunk> {
  const t0 = performance.now();
  const done = (f: File, shrunk: boolean, why: string): Shrunk => ({ file: f, shrunk, why, ms: Math.round(performance.now() - t0) });
  const plan = shrinkPlan(file, spec);
  if (!plan.shrink) return done(file, false, plan.why);
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    return done(file, false, "this browser can't decode it; the server will");
  }
  try {
    const { w, h } = fitSize(bitmap.width, bitmap.height);
    const blob = await draw(bitmap, w, h);
    if (!blob || blob.size >= file.size) return done(file, false, "not smaller");
    const name = file.name.replace(/\.[^.]+$/, "") + ".jpg";
    return done(new File([blob], name, { type: "image/jpeg", lastModified: file.lastModified }), true,
      `${bitmap.width}x${bitmap.height} → ${w}x${h}`);
  } catch {
    return done(file, false, "shrink failed");
  } finally {
    bitmap.close();
  }
}

async function draw(bitmap: ImageBitmap, w: number, h: number): Promise<Blob | null> {
  if (typeof OffscreenCanvas !== "undefined") {
    const c = new OffscreenCanvas(w, h);
    const g = c.getContext("2d");
    if (!g) return null;
    paint(g, bitmap, w, h);
    return c.convertToBlob({ type: "image/jpeg", quality: QUALITY });
  }
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const g = c.getContext("2d");
  if (!g) return null;
  paint(g, bitmap, w, h);
  return new Promise((resolve) => c.toBlob(resolve, "image/jpeg", QUALITY));
}

function paint(g: OffscreenCanvasRenderingContext2D | CanvasRenderingContext2D, bitmap: ImageBitmap, w: number, h: number) {
  g.fillStyle = "#fff"; // a transparent PNG becomes white, as on the server
  g.fillRect(0, 0, w, h);
  g.imageSmoothingEnabled = true;
  g.imageSmoothingQuality = "high";
  g.drawImage(bitmap, 0, 0, w, h);
}
