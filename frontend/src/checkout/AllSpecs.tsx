import { useMemo, useState } from "react";
import { Link } from "react-router";
import { GROUPS } from "../shared/groups";
import { specMatches } from "../shared/format";
import { useCatalog } from "../shared/useCatalog";
import { ErrorText, Shell, Spinner } from "../shared/ui";
import { SpecCard } from "./SpecCard";

/** Every spec in one searchable list. Home shows the groups; this is for people who know what they want. */
export function AllSpecs() {
  const { specs, error } = useCatalog();
  const [q, setQ] = useState("");
  const groups = useMemo(() => {
    const list = (specs ?? []).filter((s) => specMatches(s, q));
    return GROUPS.map((g) => ({ g, specs: list.filter((s) => s.category === g.category) })).filter((x) => x.specs.length);
  }, [specs, q]);

  return (
    <Shell wide>
      <Link to="/" className="text-sm font-medium text-brand underline">← Home</Link>
      <h1 className="mb-3 mt-3 text-3xl font-bold tracking-tight">All specs</h1>
      <label className="mb-5 block">
        <span className="sr-only">Search</span>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} data-testid="all-search"
          placeholder="Search: KYC selfie, PAN card, bank statement, passport…"
          className="w-full rounded-xl border border-line bg-white px-4 py-3 text-base outline-none focus:border-brand-2" />
      </label>
      <ErrorText error={error} />
      {!specs && !error && <div className="py-10 text-center text-muted"><Spinner /></div>}
      {specs && groups.length === 0 && <p className="text-muted">Nothing matches “{q}”.</p>}
      {groups.map(({ g, specs: list }) => (
        <section key={g.slug} className="mb-8">
          <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-muted">{g.title}</h2>
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {list.map((s) => <li key={s.code}><SpecCard s={s} /></li>)}
          </ul>
        </section>
      ))}
    </Shell>
  );
}
