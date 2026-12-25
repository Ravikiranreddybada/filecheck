import type { ItemState, OrderItem, OrderState, OutputRule, Spec } from "./api";

export function rupees(paise: number): string {
  const r = Math.floor(paise / 100);
  const p = paise % 100;
  return `₹${r.toLocaleString("en-IN")}${p ? "." + String(p).padStart(2, "0") : ""}`;
}

/** "630×810 px · JPEG · 50–100 KB" */
export function outputLine(o: OutputRule): string {
  const parts: string[] = [];
  if (o.width && o.height) parts.push(`${o.width}×${o.height} px`);
  else if (o.min_width && o.max_width && o.format === "JPEG") parts.push(`${o.min_width}–${o.max_width} px wide`);
  else if (o.max_width) parts.push(`up to ${o.max_width} px wide`);
  else if (o.min_side) parts.push(`card shape, at least ${o.min_side} px`);
  if (o.page) parts.push(o.page);
  if (o.format) parts.push(o.format === "JPEG" ? "JPG" : o.format);
  if (o.max_kb) parts.push(o.min_kb && o.min_kb > 1 ? `${o.min_kb}–${o.max_kb} KB` : `up to ${o.max_kb} KB`);
  return parts.join(" · ");
}

export const CATEGORY_NAMES: Record<string, string> = {
  cards: "Card issuers and fintechs: card art, card photos",
  kyc: "Banking and KYC: cards, loans, fintech apps",
  passport_visa: "Passport and visa",
  exam: "Exam forms",
  document: "ID and certificate PDFs",
};

export const KIND_NOUN: Record<string, string> = {
  photo: "photo", signature: "signature", document: "document", image: "image",
};

export function acceptAttr(accept: string[]): string {
  const map: Record<string, string> = {
    jpeg: "image/jpeg,.jpg,.jpeg", png: "image/png,.png", heic: "image/heic,.heic,.heif",
    webp: "image/webp,.webp", pdf: "application/pdf,.pdf",
  };
  return accept.map((a) => map[a] ?? `.${a}`).join(",");
}

export function acceptWords(accept: string[]): string {
  return accept.map((a) => (a === "jpeg" ? "JPG" : a.toUpperCase())).join(", ");
}

export const ITEM_STATE_TEXT: Record<ItemState, string> = {
  waiting_file: "Waiting for your file",
  checking: "Checking your file",
  needs_customer: "Needs your action",
  ready: "Passed the checks",
  in_review: "In review by our staff",
  approved: "Approved, preparing your link",
  delivered: "Ready to download",
  refunded: "Refunded",
  removed: "Removed",
};

export const ORDER_STATE_TEXT: Record<OrderState, string> = {
  open: "Add your files",
  awaiting_payment: "Ready to pay",
  paid: "Paid, in review",
  expired: "Expired",
  complete: "Complete",
  closed: "Closed",
};

/** The 5 steps shown at the top of the order page (pattern P5). */
export const STEPS = ["Upload", "Check", "Pay", "Review", "Download"] as const;

export function stepOf(state: OrderState, items: OrderItem[]): number {
  if (state === "complete" || state === "closed") return 4;
  if (state === "paid") return items.every((i) => i.state === "delivered" || i.state === "refunded") ? 4 : 3;
  if (state === "awaiting_payment") return 2;
  if (state === "expired") return 2;
  if (items.some((i) => i.state === "checking" || i.state === "ready" || i.state === "needs_customer")) return 1;
  return 0;
}

export const RULE_TEXT: Record<string, string> = {
  file_type: "File type",
  one_face: "One face",
  face_visible: "Face fully visible",
  head_size: "Head size",
  head_ratio: "Head fills the photo",
  head_straight: "Head straight",
  sharp: "Sharp, not blurry",
  grain: "Low grain (measured)",
  light: "Even light",
  background: "Plain background",
  pixels: "Pixel size",
  kb: "File size (KB)",
  format: "Format",
  no_hidden_data: "Hidden data removed",
  ink_found: "Signature found",
  ink_colour: "Ink colour",
  ink_fill: "Signature fills the box",
  paper: "Plain white paper",
  signature_count: "Number of signatures",
  no_aadhaar: "Not an Aadhaar card",
  readable: "Text is readable",
  text_found: "Text found",
  pages: "Pages",
};

export function ruleName(rule: string): string {
  return RULE_TEXT[rule] ?? rule.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

export function specMatches(s: Spec, q: string): boolean {
  const t = q.trim().toLowerCase();
  if (!t) return true;
  return [s.name, s.country, s.category, s.kind].join(" ").toLowerCase().includes(t);
}

export function timeLeft(iso: string, now = Date.now()): string {
  const ms = new Date(iso).getTime() - now;
  if (ms <= 0) return "ended";
  const h = Math.floor(ms / 3_600_000);
  const m = Math.floor((ms % 3_600_000) / 60_000);
  return h ? `${h} h ${m} min` : `${m} min`;
}
