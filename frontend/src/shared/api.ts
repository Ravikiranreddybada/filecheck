// One small client for the FastAPI backend. Every route is under /api (see backend/app/api).
import { shrinkImage, type ShrinkSpec } from "./shrink";

export type FormField = {
  name: string;
  label: string;
  type: "text" | "select";
  required?: boolean;
  max_length?: number;
  options?: (string | number)[];
  option_labels?: Record<string, string>; // what the customer reads for each option
  default?: string | number;
};

export type OutputRule = {
  format?: string;
  width?: number;
  height?: number;
  min_width?: number;
  max_width?: number;
  min_kb?: number;
  max_kb?: number;
  page?: string;
  min_side?: number; // card photo: the short side at least this many px
};

export type Spec = {
  code: string;
  name: string;
  category: "passport_visa" | "exam" | "document" | string;
  country: string;
  kind: "photo" | "signature" | "document" | "image";
  price_paise: number;
  status: string;
  checked_on: string;
  source_url: string;
  accept: string[];
  output: OutputRule;
  check_only: boolean;
  payment_card?: boolean; // a card photo for a card check: digits masked, original deleted at once
  form_fields: FormField[];
  background?: string | null; // "white", "light"… when the rule fixes one
  ratio?: number | null; // width / height of the delivered file, when the rule fixes a shape
};

type Expect = "pass" | "fail" | "weak";
export type Sample = {
  code: string; title: string; for: string; expect: Expect; url: string;
  specs?: string[] | null; // made for these specs only
  expect_for?: Record<string, Expect>; // a different result for one spec
};

export type CheckRow = { stage: string; rule: string; passed: boolean; measured: string; message: string };

export type ItemState =
  | "waiting_file" | "checking" | "needs_customer" | "ready" | "in_review"
  | "approved" | "delivered" | "refunded" | "removed";

export type OrderItem = {
  id: string;
  number: number;
  label: string;
  state: ItemState;
  reason: string;
  waiting_for: "file" | "fields" | "nothing" | "confirmed";
  price_paise: number;
  options: Record<string, unknown>;
  spec: { code: string; name: string; kind: string; fields: string[]; output: OutputRule; accept: string[]; check_only: boolean };
  checks: CheckRow[];
  has_preview: boolean;
  fields: Record<string, string>;
  downloadable: boolean;
  download_until: string | null;
  staff_offline: boolean;
  overlay: { w: number; h: number; head_top_pct: number; head_bottom_pct: number } | null; // preview rulers
};

export type OrderState = "open" | "awaiting_payment" | "paid" | "expired" | "complete" | "closed";

export type Order = {
  id: string;
  code: string;
  state: OrderState;
  channel: string;
  total_paise: number;
  created_at: string;
  expires_at: string | null;
  payments: "fake" | "razorpay";
  items: OrderItem[];
  zip: { files: number; until: string; size_bytes: number } | null;
};

export type Checkout = {
  provider: "fake" | "razorpay";
  order_id: string;
  amount: number;
  currency: string;
  name: string;
  key_id?: string;
};

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

function csrf(): string {
  return document.cookie.split("; ").find((c) => c.startsWith("fc_csrf="))?.slice(8) ?? "";
}

const WAKING = [502, 503, 504];
export const WAKE_WAITS_MS = [2000, 4000, 8000, 15000, 15000];

export async function api<T>(path: string, init: RequestInit & { token?: string; json?: unknown } = {}): Promise<T> {
  const { token, json, ...rest } = init;
  const headers = new Headers(rest.headers);
  if (token) headers.set("X-Order-Token", token);
  let body = rest.body;
  if (json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(json);
  }
  const method = (rest.method ?? "GET").toUpperCase();
  if (path.startsWith("/api/ops") && method !== "GET") headers.set("X-CSRF-Token", csrf());
  const send = () => fetch(path, { ...rest, headers, body, credentials: "same-origin" });
  let r = await send();
  // A sleeping free-plan server answers 502 for up to a minute while it wakes. Only reads are safe to repeat.
  for (let i = 0; method === "GET" && WAKING.includes(r.status) && i < WAKE_WAITS_MS.length; i++) {
    await new Promise((done) => setTimeout(done, WAKE_WAITS_MS[i]));
    r = await send();
  }
  if (!r.ok) throw errorFrom(r.status, await r.text().catch(() => ""));
  return r.status === 204 ? (undefined as T) : ((await r.json()) as T);
}

/** The server's error message, from a FastAPI error body. */
export function errorFrom(status: number, body: string): ApiError {
  let message = `Something went wrong (${status}).`;
  let detail: unknown;
  try {
    const d = JSON.parse(body);
    detail = d.detail;
    if (typeof d.detail === "string") message = d.detail;
    else if (Array.isArray(d.detail)) message = "Please check the form and try again.";
    else if (d.detail && typeof d.detail.message === "string") message = d.detail.message;
  } catch {
    /* not JSON */
  }
  return new ApiError(status, message, detail);
}

// ---------- customer ----------
export const getSpecs = () => api<Spec[]>("/api/specs");
export const getSamples = () => api<Sample[]>("/api/samples");

export const createOrder = (spec_code: string, options: Record<string, unknown>, person_label: string) =>
  api<{ id: string; code: string; token: string }>("/api/orders", {
    method: "POST",
    json: { spec_code, options, person_label, consent: true },
  });

export const getOrder = (id: string, token: string) => api<Order>(`/api/orders/${id}`, { token });

export const addItem = (id: string, token: string, spec_code: string, options: Record<string, unknown>,
  person_label: string) =>
  api<{ id: string }>(`/api/orders/${id}/items`, { method: "POST", token, json: { spec_code, options, person_label } });

export type UploadProgress = { phase: "preparing" | "uploading" | "checking"; loaded: number; total: number };
export type UploadOptions = {
  spec?: ShrinkSpec; // when given, a big photo is made smaller first (shared/shrink.ts)
  onProgress?: (p: UploadProgress) => void;
  signal?: AbortSignal;
};

/** Upload one file with progress. Retries twice on a network error or a server error, with one
 *  Idempotency-Key, so a retry of an upload that did arrive never starts a second check. */
export async function uploadFile(id: string, token: string, itemId: string, file: File,
  opts: UploadOptions = {}): Promise<Order> {
  opts.onProgress?.({ phase: "preparing", loaded: 0, total: file.size });
  const send = opts.spec ? (await shrinkImage(file, opts.spec)).file : file;
  const key = typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const url = `/api/orders/${id}/items/${itemId}/file`;
  for (let attempt = 0; ; attempt++) {
    try {
      return await xhrUpload(url, token, key, send, opts);
    } catch (e) {
      const retry = e instanceof ApiError && (e.status === 0 || e.status >= 500) && !opts.signal?.aborted;
      if (!retry || attempt >= UPLOAD_RETRIES) throw e;
      await new Promise((r) => setTimeout(r, 1000 * 3 ** attempt));
    }
  }
}

export const UPLOAD_RETRIES = 2;

function xhrUpload(url: string, token: string, key: string, file: File, opts: UploadOptions): Promise<Order> {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", url);
    x.setRequestHeader("X-Order-Token", token);
    x.setRequestHeader("Idempotency-Key", key);
    x.upload.onprogress = (e) => opts.onProgress?.({ phase: "uploading", loaded: e.loaded, total: e.lengthComputable ? e.total : file.size });
    x.upload.onload = () => opts.onProgress?.({ phase: "checking", loaded: file.size, total: file.size });
    x.onload = () => {
      if (x.status >= 200 && x.status < 300) {
        try { resolve(JSON.parse(x.responseText) as Order); } catch { reject(new ApiError(x.status, "The server sent a bad reply.")); }
      } else reject(errorFrom(x.status, x.responseText));
    };
    x.onerror = () => reject(new ApiError(0, "The upload stopped. Check your connection."));
    x.onabort = () => reject(new ApiError(0, "Upload cancelled."));
    if (opts.signal) {
      if (opts.signal.aborted) { reject(new ApiError(0, "Upload cancelled.")); return; }
      opts.signal.addEventListener("abort", () => x.abort(), { once: true });
    }
    const form = new FormData();
    form.append("file", file);
    x.send(form);
  });
}

export const sendSample = (id: string, token: string, itemId: string, code: string) =>
  api<Order>(`/api/orders/${id}/items/${itemId}/sample/${code}`, { method: "POST", token });

export const confirmFields = (id: string, token: string, itemId: string, values: Record<string, string>) =>
  api<Order>(`/api/orders/${id}/items/${itemId}/fields`, { method: "PUT", token, json: { values } });

export const removeItem = (id: string, token: string, itemId: string) =>
  api<Order>(`/api/orders/${id}/items/${itemId}`, { method: "DELETE", token });

export const deleteFiles = (id: string, token: string) =>
  api<{ deleted: number; order: Order }>(`/api/orders/${id}/files`, { method: "DELETE", token });

export const startPay = (id: string, token: string) => api<Checkout>(`/api/orders/${id}/pay`, { method: "POST", token });

export const fakePay = (id: string, token: string, result: "pay" | "fail") =>
  api<{ webhook: string }>(`/api/orders/${id}/pay/fake`, { method: "POST", token, json: { result } });

export const previewUrl = (id: string, token: string, itemId: string, v: string) =>
  `/api/orders/${id}/items/${itemId}/preview?t=${encodeURIComponent(token)}&v=${encodeURIComponent(v)}`;

export const downloadUrl = (id: string, token: string, itemId: string) =>
  `/api/orders/${id}/items/${itemId}/download?t=${encodeURIComponent(token)}`;

export const zipUrl = (id: string, token: string) => `/api/orders/${id}/zip?t=${encodeURIComponent(token)}`;

// ---------- bulk order (V2) ----------
export type BulkRowError = { row: number; file: string; error: string };
export type BulkResult = {
  id: string;
  code: string;
  token: string;
  added: { row: number; file: string; item_id: string }[];
  errors: BulkRowError[];
  unused_files: string[];
};

export function sendBulk(csv: File, files: File[]): Promise<BulkResult> {
  const form = new FormData();
  form.append("csv", csv);
  for (const f of files) form.append("files", f, f.name);
  form.append("consent", "true");
  return api<BulkResult>("/api/bulk", { method: "POST", body: form });
}
