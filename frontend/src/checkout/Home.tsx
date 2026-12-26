import { useState } from "react";
import { Link } from "react-router";
import { Card, ErrorText, Shell } from "../shared/ui";
import { useCatalog } from "../shared/useCatalog";
import { recentOrders } from "../order/recent";
import { ChooseDocument } from "./ChooseDocument";
import { Faq, HowItWorks } from "./Explain";
import { GroupTiles } from "./GroupTiles";

export function Home() {
  const { specs, samples, error } = useCatalog();
  const [choosing, setChoosing] = useState(false);
  const [start, setStart] = useState<string | undefined>();
  const choose = (code?: string) => { setStart(code); setChoosing(true); };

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

      <h2 id="groups" className="mb-4 scroll-mt-6 text-2xl font-bold tracking-tight">What are you uploading?</h2>
      <ErrorText error={error} />
      <GroupTiles specs={error ? [] : specs} />
      <p className="mb-10 mt-4 text-sm">
        <Link to="/specs" id="all-specs" data-testid="all-specs-link" className="font-semibold text-brand underline">Search all specs</Link>
      </p>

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
          <a href="#groups" className="inline-flex min-h-14 items-center rounded-full px-6 text-base font-semibold text-brand ring-1 ring-line hover:ring-brand-2">
            Browse by group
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
