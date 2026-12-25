import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { getSamples, getSpecs, type Sample, type Spec } from "../shared/api";
import { CATEGORY_NAMES, outputLine, rupees, specMatches } from "../shared/format";
import { Badge, Card, ErrorText, Shell, Spinner } from "../shared/ui";
import { recentOrders } from "../order/recent";
import { ChooseDocument } from "./ChooseDocument";
import { Faq, HowItWorks } from "./Explain";

const ORDER = ["kyc", "cards", "passport_visa", "exam", "document"]; // banking and KYC first (e2e/kyc.spec.ts)

export function Home() {
  const [specs, setSpecs] = useState<Spec[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [samples, setSamples] = useState<Sample[]>([]);
  const [choosing, setChoosing] = useState(false);
  const [start, setStart] = useState<string | undefined>();

  useEffect(() => {
    getSpecs().then(setSpecs).catch((e: Error) => setError(e.message));
    getSamples().then(setSamples).catch(() => setSamples([]));
  }, []);
  const choose = (code?: string) => { setStart(code); setChoosing(true); };

  const groups = useMemo(() => {
    const list = (specs ?? []).filter((s) => specMatches(s, q));
    return ORDER.map((c) => ({ c, specs: list.filter((s) => s.category === c) })).filter((g) => g.specs.length);
  }, [specs, q]);

  const recent = recentOrders();

  return (
    <Shell wide>
      <Hero onChoose={() => choose("kyc_selfie")} ready={!!specs?.length} />
      <ChooseDocument specs={specs ?? []} samples={samples} open={choosing} onClose={() => setChoosing(false)} start={start} />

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

      <h2 id="all-specs" className="mb-3 scroll-mt-6 text-2xl font-bold tracking-tight">All specs</h2>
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
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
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

/** The first screen: one promise, one main action, and a before → after picture of our own sample. */
function Hero({ onChoose, ready }: { onChoose: () => void; ready: boolean }) {
  const facts = ["Checked against the official rule", "Private files, deleted after 7 days", "Also on WhatsApp"];
  return (
    <section className="mb-12 grid items-center gap-10 pt-2 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] md:pt-8" data-testid="hero">
      <div>
        <h1 className="text-[34px] font-bold leading-[1.08] tracking-tight sm:text-5xl">
          KYC photos and documents, right the first time
        </h1>
        <span aria-hidden className="mt-5 block h-1 w-16 rounded-full bg-accent" />
        <p className="mt-5 max-w-[34rem] text-lg text-muted">
          A 3:4 selfie for a card or loan app, a PAN card image, a bank statement or a passport photo. Upload from your
          phone: we crop, resize and compress to the exact pixels and KB, and tell you what to fix before you pay.
        </p>
        <div className="mt-7 flex flex-wrap gap-3">
          <button type="button" onClick={onChoose} disabled={!ready} data-testid="hero-choose"
            className="min-h-14 rounded-full bg-brand px-8 text-base font-semibold text-white shadow-md transition hover:bg-brand-2 disabled:opacity-60">
            {ready ? "Choose a document" : "Loading documents…"}
          </button>
          <a href="#all-specs" className="inline-flex min-h-14 items-center rounded-full px-6 text-base font-semibold text-brand ring-1 ring-line hover:ring-brand-2">
            See all specs
          </a>
        </div>
        <ul className="mt-7 flex flex-wrap gap-x-5 gap-y-2 text-sm font-medium">
          {facts.map((f) => <li key={f} className="flex items-center gap-1.5"><span className="text-ok">✓</span>{f}</li>)}
        </ul>
      </div>

      <div aria-hidden className="relative mx-auto w-full max-w-[30rem] pb-6 pl-2 pr-7 pt-10 sm:pl-6">
        <div className="absolute inset-y-0 left-[22%] right-0 rounded-[2.5rem] bg-brand" />
        <div className="absolute right-0 top-0 h-24 w-24 rounded-full bg-accent/90" />
        <div className="relative grid grid-cols-[minmax(0,.8fr)_minmax(0,1fr)] items-center gap-5">
          <div className="-rotate-6 rounded-2xl bg-white p-1.5 shadow-xl">
            <img src="/sample-portrait.jpg" alt="" className="aspect-square w-full rounded-xl object-cover" />
            <span className="block px-1 py-1 text-[11px] font-semibold text-muted">Before · iPhone HEIC, 829 KB</span>
          </div>
          <div className="relative">
            <span className="absolute -left-8 top-1/2 z-10 grid h-11 w-11 -translate-y-1/2 place-items-center rounded-full bg-accent text-xl font-bold text-ink shadow-lg">→</span>
            <div className="rounded-xl bg-white p-2 shadow-2xl">
              <div className="relative mr-5 mt-5" style={{ aspectRatio: "900/1200" }}>
                <img src="/sample-portrait.jpg" alt="" className="h-full w-full rounded object-cover object-[50%_25%]" />
                <span className="absolute inset-x-0 -top-5 flex h-4 justify-center border-x border-t border-dashed border-ink/60">
                  <span className="-mt-3 rounded bg-ink px-1.5 text-[10px] font-bold text-white">900 px</span></span>
                <span className="absolute inset-y-0 -right-5 flex w-4 items-center border-y border-r border-dashed border-ink/60">
                  <span className="translate-x-2 rotate-90 whitespace-nowrap rounded bg-ink px-1.5 text-[10px] font-bold text-white">1200 px</span></span>
              </div>
              <span className="mt-2 flex items-center justify-between gap-2 px-1 text-[11px] font-semibold">
                <span className="text-muted">After · JPG</span>
                <span className="rounded-full bg-ok-bg px-2 py-0.5 text-ok">141 KB ✓</span>
              </span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
