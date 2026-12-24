import { describe, expect, it } from "vitest";
import { sla } from "../ops/Queue";
import type { OrderItem, Spec } from "./api";
import { acceptAttr, acceptWords, outputLine, rupees, ruleName, specMatches, stepOf, timeLeft } from "./format";

const item = (state: OrderItem["state"]) => ({ state }) as OrderItem;

describe("format", () => {
  it("shows rupees from paise, Indian grouping", () => {
    expect(rupees(4900)).toBe("₹49");
    expect(rupees(3950)).toBe("₹39.50");
    expect(rupees(12345600)).toBe("₹1,23,456");
  });

  it("describes the output rule", () => {
    expect(outputLine({ width: 630, height: 810, format: "JPEG", min_kb: 50, max_kb: 100 }))
      .toBe("630×810 px · JPG · 50–100 KB");
    expect(outputLine({ page: "A4", format: "PDF", max_kb: 200 })).toBe("A4 · PDF · up to 200 KB");
  });

  it("maps accepted types", () => {
    expect(acceptAttr(["jpeg", "pdf"])).toBe("image/jpeg,.jpg,.jpeg,application/pdf,.pdf");
    expect(acceptWords(["jpeg", "heic"])).toBe("JPG, HEIC");
  });

  it("names rules, with a fallback for new ones", () => {
    expect(ruleName("kb")).toBe("File size (KB)");
    expect(ruleName("new_rule_x")).toBe("New rule x");
  });

  it("puts the order on the right step", () => {
    expect(stepOf("open", [item("waiting_file")])).toBe(0);
    expect(stepOf("open", [item("checking")])).toBe(1);
    expect(stepOf("awaiting_payment", [item("ready")])).toBe(2);
    expect(stepOf("paid", [item("in_review")])).toBe(3);
    expect(stepOf("paid", [item("delivered"), item("refunded")])).toBe(4);
    expect(stepOf("complete", [])).toBe(4);
  });

  it("searches specs", () => {
    const s = { name: "Indian passport photo", country: "IN", category: "passport_visa", kind: "photo" } as Spec;
    expect(specMatches(s, "")).toBe(true);
    expect(specMatches(s, " Passport ")).toBe(true);
    expect(specMatches(s, "signature")).toBe(false);
  });

  it("counts time left", () => {
    const now = Date.parse("2026-01-01T00:00:00Z");
    expect(timeLeft("2026-01-01T02:05:00Z", now)).toBe("2 h 5 min");
    expect(timeLeft("2026-01-01T00:30:00Z", now)).toBe("30 min");
    expect(timeLeft("2025-12-31T23:00:00Z", now)).toBe("ended");
  });

  it("colours the SLA timer", () => {
    expect(sla(null).tone).toBe("muted");
    expect(sla(3600)).toEqual({ text: "60 min left", tone: "ok" });
    expect(sla(300).tone).toBe("warn");
    expect(sla(-120)).toEqual({ text: "2 min late", tone: "bad" });
  });
});
