import { Link } from "react-router";
import type { Spec } from "../shared/api";
import { outputLine, rupees } from "../shared/format";
import { Badge } from "../shared/ui";

export function RuleBadges({ s }: { s: Spec }) {
  return (
    <>
      {s.check_only && <Badge tone="warn">Check only</Badge>}
      {s.status === "verified" && <Badge tone="ok">Rule checked {s.checked_on}</Badge>}
      {s.status === "our_rule" && <Badge tone="muted">{s.output.page === "A4" ? "Our A4 rule" : "Our rule"}</Badge>}
    </>
  );
}

/** The plain spec card used by the All specs list. */
export function SpecCard({ s }: { s: Spec }) {
  return (
    <Link to={`/s/${s.code}`} data-testid={`spec-${s.code}`}
      className="flex h-full flex-col rounded-[var(--radius-card)] bg-white p-4 ring-1 ring-line transition hover:ring-brand-2">
      <span className="flex items-start justify-between gap-3">
        <span className="font-semibold">{s.name}</span>
        <span className="shrink-0 font-bold text-brand tabular">{rupees(s.price_paise)}</span>
      </span>
      <span className="mt-1 text-sm text-muted tabular">{outputLine(s.output)}</span>
      <span className="mt-3 flex flex-wrap gap-1.5"><RuleBadges s={s} /></span>
    </Link>
  );
}
