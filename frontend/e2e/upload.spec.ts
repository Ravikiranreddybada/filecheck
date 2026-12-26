import { expect, test, type Page } from "@playwright/test";
import { fileURLToPath } from "node:url";

// docs/plan-ui-speed.md, phase 2: big photos are made smaller in the browser; HEIC the browser
// can't decode goes up as it is and the server decodes it. Needs the API running (see playwright.config.ts).
const HEIC = fileURLToPath(new URL("../../backend/app/samples/files/photo_good.heic", import.meta.url));

/** A 12 MP JPEG made in the page from the sample portrait, with light noise so it is camera-sized. */
async function bigJpeg(page: Page): Promise<Buffer> {
  const b64 = await page.evaluate(async () => {
    const img = await createImageBitmap(await (await fetch("/api/samples/photo_good")).blob());
    const c = new OffscreenCanvas(4032, 4032);
    const g = c.getContext("2d")!;
    g.drawImage(img, 0, 0, 4032, 4032);
    const d = g.getImageData(0, 0, 4032, 4032);
    for (let i = 0; i < d.data.length; i += 4) {
      const n = (Math.random() - 0.5) * 14;
      d.data[i] += n; d.data[i + 1] += n; d.data[i + 2] += n;
    }
    g.putImageData(d, 0, 0);
    const blob = await c.convertToBlob({ type: "image/jpeg", quality: 0.97 });
    const bytes = new Uint8Array(await blob.arrayBuffer());
    let s = "";
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return btoa(s);
  });
  return Buffer.from(b64, "base64");
}

/**
 * Size of the file in each upload, read in the page: Chromium doesn't show multipart blob bodies to
 * Playwright (postDataBuffer() and sizes() are empty), so wrap XMLHttpRequest.send and look at the form.
 */
async function recordUploads(page: Page) {
  await page.addInitScript(() => {
    const w = window as unknown as { __sent: number[] };
    w.__sent = [];
    const send = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function (body) {
      if (body instanceof FormData) {
        const f = body.get("file");
        if (f instanceof Blob) w.__sent.push(f.size);
      }
      return send.call(this, body);
    };
  });
}

async function sentSize(page: Page): Promise<number> {
  await page.waitForFunction(() => (window as unknown as { __sent: number[] }).__sent.length > 0);
  return page.evaluate(() => (window as unknown as { __sent: number[] }).__sent[0]);
}

// Making and shrinking a 12 MP JPEG is slow on a CI runner, so these tests get more time than the rest.
test.describe.configure({ timeout: 120_000 });

async function openSpec(page: Page, code = "in_passport_photo") {
  await recordUploads(page);
  await page.goto(`/s/${code}`);
  await page.getByTestId("consent").check();
}

test("a big photo is made smaller before upload and still passes", async ({ page }) => {
  await openSpec(page);
  const original = await bigJpeg(page);
  expect(original.length).toBeGreaterThan(3_000_000);
  const sent = page.waitForRequest((r) => r.method() === "POST" && /\/items\/[^/]+\/file$/.test(r.url()));
  await page.getByTestId("file-input").setInputFiles({ name: "IMG_1234.jpg", mimeType: "image/jpeg", buffer: original });
  const req = await sent;
  expect(req.headers()["idempotency-key"]).toBeTruthy();
  const size = await sentSize(page);
  expect(size, "upload body is smaller than the original").toBeGreaterThan(50_000);
  expect(size, "upload body is smaller than the original").toBeLessThan(original.length * 0.7);
  await expect(page).toHaveURL(/\/o\/.+\?t=/, { timeout: 30_000 });
  await expect(page.getByTestId("item-1")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
});

test("HEIC that the browser can't decode goes up as it is and the server reads it", async ({ page }) => {
  await openSpec(page);
  await page.getByTestId("file-input").setInputFiles(HEIC);
  await expect(page).toHaveURL(/\/o\/.+\?t=/, { timeout: 30_000 });
  await expect(page.getByTestId("item-1")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
});

test("a check-only spec gets the original bytes", async ({ page }) => {
  await openSpec(page, "uk_passport_photo");
  const original = await bigJpeg(page);
  const sent = page.waitForRequest((r) => r.method() === "POST" && /\/items\/[^/]+\/file$/.test(r.url()));
  await page.getByTestId("file-input").setInputFiles({ name: "uk.jpg", mimeType: "image/jpeg", buffer: original });
  await sent;
  expect(await sentSize(page)).toBe(original.length); // the original, byte for byte
});

test("the checking screen shows the real steps, then the result with rulers", async ({ page }) => {
  await openSpec(page);
  const stream = page.waitForResponse((r) => /\/api\/orders\/[^/]+\/events\?t=/.test(r.url()));
  await page.getByTestId("file-input").setInputFiles(HEIC);
  await expect(page).toHaveURL(/\/o\/.+\?t=.+&item=/, { timeout: 30_000 });
  expect((await stream).headers()["content-type"]).toContain("text/event-stream");
  await expect(page.getByTestId("check-progress")).toBeVisible();
  await expect(page.getByTestId("item-1")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  await expect(page.getByTestId("check-progress")).toBeHidden();
  await expect(page.getByTestId("rulers")).toBeVisible();
  await expect(page.getByTestId("check-pills")).toContainText("✓");
  await page.getByTestId("retake").click();
  await expect(page.getByTestId("file-input")).toBeAttached();
});
