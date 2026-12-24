import { afterEach, describe, expect, it, vi } from "vitest";
import { uploadFile } from "./api";
import { MAX_SIDE, SKIP_BELOW_BYTES, fitSize, shrinkImage, shrinkPlan } from "./shrink";

const photo = { kind: "photo", check_only: false };
const big = (name = "IMG_0001.HEIC", type = "image/heic") => ({ name, type, size: 10_000_000 });

describe("shrink rules (plan-ui-speed phase 2)", () => {
  it("shrinks big photos, HEIC included", () => {
    expect(shrinkPlan(big(), photo)).toEqual({ shrink: true });
    expect(shrinkPlan(big("a.jpg", "image/jpeg"), photo)).toEqual({ shrink: true });
    expect(shrinkPlan(big("a.heic", ""), photo)).toEqual({ shrink: true }); // some phones send no type
  });

  it("never touches check-only specs, PDFs or small files", () => {
    expect(shrinkPlan(big(), { kind: "photo", check_only: true }).shrink).toBe(false);
    expect(shrinkPlan(big("scan.pdf", "application/pdf"), { kind: "document" }).shrink).toBe(false);
    expect(shrinkPlan({ ...big("a.jpg", "image/jpeg"), size: SKIP_BELOW_BYTES - 1 }, photo).shrink).toBe(false);
    expect(shrinkPlan(big("notes.txt", "text/plain"), photo).shrink).toBe(false);
  });

  it("fits the long side and never enlarges", () => {
    expect(fitSize(4032, 3024)).toEqual({ w: MAX_SIDE, h: 2400 });
    expect(fitSize(3024, 4032)).toEqual({ w: 2400, h: MAX_SIDE });
    expect(fitSize(8064, 6048)).toEqual({ w: MAX_SIDE, h: 2400 });
    expect(fitSize(1200, 900)).toEqual({ w: 1200, h: 900 });
  });

  it("sends the original when the browser can't decode it", async () => {
    vi.stubGlobal("createImageBitmap", () => Promise.reject(new Error("HEIC not supported")));
    const f = new File([new Uint8Array(2_000_000)], "IMG.HEIC", { type: "image/heic" });
    const r = await shrinkImage(f, photo);
    expect(r.file).toBe(f);
    expect(r.shrunk).toBe(false);
  });
});

// A fake XMLHttpRequest: each send() takes the next scripted result.
type Script = { status: number; body?: string } | "network";
let script: Script[] = [];
const sent: { headers: Record<string, string> }[] = [];

class FakeXHR {
  status = 0;
  responseText = "";
  headers: Record<string, string> = {};
  upload: { onprogress?: (e: ProgressEvent) => void; onload?: () => void } = {};
  onload?: () => void;
  onerror?: () => void;
  onabort?: () => void;
  open() {}
  setRequestHeader(k: string, v: string) { this.headers[k] = v; }
  abort() { this.onabort?.(); }
  send() {
    sent.push({ headers: this.headers });
    const next = script.shift() ?? "network";
    setTimeout(() => {
      if (next === "network") return this.onerror?.();
      this.upload.onprogress?.({ loaded: 50, total: 100, lengthComputable: true } as ProgressEvent);
      this.upload.onload?.();
      this.status = next.status;
      this.responseText = next.body ?? "{}";
      this.onload?.();
    }, 0);
  }
}

describe("upload with retries (plan-ui-speed phase 2)", () => {
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); script = []; sent.length = 0; });

  it("retries a dropped connection with the same Idempotency-Key, and reports progress", async () => {
    vi.stubGlobal("XMLHttpRequest", FakeXHR);
    vi.useFakeTimers();
    script = ["network", { status: 502 }, { status: 200, body: '{"id":"o1","items":[]}' }];
    const phases: string[] = [];
    const p = uploadFile("o1", "tok", "i1", new File(["x"], "a.jpg", { type: "image/jpeg" }),
      { onProgress: (e) => phases.push(e.phase) });
    await vi.runAllTimersAsync();
    await expect(p).resolves.toMatchObject({ id: "o1" });
    expect(sent).toHaveLength(3);
    const keys = new Set(sent.map((s) => s.headers["Idempotency-Key"]));
    expect(keys.size).toBe(1);
    expect(sent[0].headers["X-Order-Token"]).toBe("tok");
    expect(phases).toContain("uploading");
  });

  it("does not retry a refused file and shows the server's message", async () => {
    vi.stubGlobal("XMLHttpRequest", FakeXHR);
    script = [{ status: 422, body: '{"detail":"This file type is not supported."}' }];
    await expect(uploadFile("o1", "tok", "i1", new File(["x"], "a.txt"))).rejects.toMatchObject({
      status: 422, message: "This file type is not supported.",
    });
    expect(sent).toHaveLength(1);
  });

  it("stops at once when cancelled", async () => {
    vi.stubGlobal("XMLHttpRequest", FakeXHR);
    script = ["network", "network", "network"];
    const c = new AbortController();
    c.abort();
    await expect(uploadFile("o1", "tok", "i1", new File(["x"], "a.jpg"), { signal: c.signal })).rejects.toMatchObject({
      message: "Upload cancelled.",
    });
  });
});
