import { Link } from "react-router";
import type { Spec } from "../shared/api";
import { rupees } from "../shared/format";
import { GROUPS } from "../shared/groups";

/** Home: one tile per group that has documents on sale. While specs load, five grey placeholders. */
export function GroupTiles({ specs }: { specs: Spec[] | null }) {
  if (!specs) {
    return (
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5" aria-hidden>
        {GROUPS.map((g, i) => <li key={g.slug} className={`h-36 animate-pulse rounded-[var(--radius-card)] bg-paper ${i === 4 ? "col-span-2 sm:col-span-1" : ""}`} />)}
      </ul>
    );
  }
  const tiles = GROUPS.map((g) => ({ g, list: specs.filter((s) => s.category === g.category) })).filter((t) => t.list.length);
  return (
    <ul className="grid grid-cols-2 gap-3 sm:grid-cols-[repeat(auto-fit,minmax(11rem,1fr))]" data-testid="group-tiles">
      {tiles.map(({ g, list }, i) => (
        <li key={g.slug} className={tiles.length % 2 && i === tiles.length - 1 ? "col-span-2 sm:col-span-1" : ""}>
          <Link to={`/g/${g.slug}`} data-testid={`group-${g.slug}`}
            className="flex h-full min-h-36 flex-col justify-between rounded-[var(--radius-card)] bg-white p-4 ring-1 ring-line transition hover:-translate-y-0.5 hover:shadow-md hover:ring-brand-2">
            <span aria-hidden className="grid h-11 w-11 place-items-center rounded-xl bg-brand/10 text-2xl">{g.icon}</span>
            <span>
              <span className="block text-base font-bold leading-tight">{g.short}</span>
              <span className="mt-1 block text-xs text-muted tabular">
                {list.length} {list.length === 1 ? "document" : "documents"} · from {rupees(Math.min(...list.map((s) => s.price_paise)))}
              </span>
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
