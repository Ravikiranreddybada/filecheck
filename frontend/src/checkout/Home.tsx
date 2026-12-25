import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { getSpecs, type Spec } from "../shared/api";
import { CATEGORY_NAMES, outputLine, rupees, specMatches } from "../shared/format";
import { Badge, Card, ErrorText, Shell, Spinner } from "../shared/ui";
import { recentOrders } from "../order/recent";
import { Faq, HowItWorks } from "./Explain";

const ORDER = ["cards", "kyc", "passport_visa", "exam", "document"];

export function Home() {
  const [specs, setSpecs] = useState<Spec[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");

  useEffect(() => {
    getSpecs().then(setSpecs).catch((e: Error) => setError(e.message));
  }, []);

  const groups = useMemo(() => {
    const list = (specs ?? []).filter((s) => specMatches(s, q));
    return ORDER.map((c) => ({ c, specs: list.filter((s) => s.category === c) })).filter((g) => g.specs.length);
  }, [specs, q]);

  const recent = recentOrders();

  return (
    <Shell>
      <div className="mb-8">
        <h1 className="text-2xl font-bold leading-tight sm:text-3xl">KYC and official photos and documents, right the first time</h1>
        <p className="mt-2 text-muted">
          A 3:4 selfie for a card or loan app, a CKYC photo, a colour PAN card image, a bank statement PDF, or a
          passport photo. Upload one file and see the check result before you pay. Every file is measured against
          the rule: pixels, shape, KB and format.
        </p>
      </div>

      {recent.length > 0 && (
        <Card className="mb-6">
          <h2 className="mb-2 text-sm font-semibold">Your recent orders on this device</h2>
          <ul className="flex flex-wrap gap-2">
            {recent.map((r) => (
              <li key={r.id}>
                <Link className="rounded-lg bg-paper px-3 py-1.5 text-sm font-medium text-brand ring-1 ring-line"
                  to={`/o/${r.id}?t=${encodeURIComponent(r.token)}`}>{r.code} · {r.name}</Link>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <label className="mb-5 block">
        <span className="sr-only">Search</span>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)}
          placeholder="Search: KYC selfie, PAN card, bank statement, passport…"
          className="w-full rounded-xl border border-line bg-white px-4 py-3 text-base outline-none focus:border-brand-2" />
      </label>

      <ErrorText error={error} />
      {!specs && !error && <div className="py-10 text-center text-muted"><Spinner /></div>}
      {specs && groups.length === 0 && <p className="text-muted">Nothing matches “{q}”.</p>}

      {groups.map((g) => (
        <section key={g.c} className="mb-8">
          <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-muted">{CATEGORY_NAMES[g.c] ?? g.c}</h2>
          <ul className="grid gap-3 sm:grid-cols-2">
            {g.specs.map((s) => (
              <li key={s.code}>
                <Link to={`/s/${s.code}`} data-testid={`spec-${s.code}`}
                  className="flex h-full flex-col rounded-[var(--radius-card)] bg-white p-4 ring-1 ring-line transition hover:ring-brand-2">
                  <span className="flex items-start justify-between gap-3">
                    <span className="font-semibold">{s.name}</span>
                    <span className="shrink-0 font-bold text-brand tabular">{rupees(s.price_paise)}</span>
                  </span>
                  <span className="mt-1 text-sm text-muted tabular">{outputLine(s.output)}</span>
                  <span className="mt-3 flex flex-wrap gap-1.5">
                    {s.check_only && <Badge tone="warn">Check only</Badge>}
                    {s.status === "verified" && <Badge tone="ok">Rule checked {s.checked_on}</Badge>}
                    {s.status === "our_rule" && <Badge tone="muted">{s.output.page === "A4" ? "Our A4 rule" : "Our rule"}</Badge>}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}

      <Card className="mt-4">
        <h2 className="mb-3 font-semibold">How it works</h2>
        <HowItWorks />
        <p className="mt-4 text-sm text-muted">
          You can also order on WhatsApp. We never change a face or a background on a passport or visa photo: if
          the background is wrong, we ask for a new photo.
        </p>
        <p className="mt-2 text-sm">
          Many files for a family or an office? <Link to="/bulk" className="font-semibold text-brand underline" data-testid="bulk-link">Send a CSV and the files in one bulk order</Link>.
        </p>
      </Card>
      <Faq className="mt-6" />
    </Shell>
  );
}
