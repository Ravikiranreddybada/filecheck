import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import type { Sample, Spec } from "../shared/api";
import { KIND_NOUN, rupees } from "../shared/format";
import { GROUPS, groupByCategory } from "../shared/groups";
import { Badge } from "../shared/ui";

/** "Choose a document" dialog and the before/after preview with rulers.
 *  The pattern follows the market leader's chooser (docs/research/photoaid/README.md); the look, words and
 *  pictures are our own. The "after" is an example crop of a made-up sample, labelled as one. */

const CAPTION: Record<string, string> = {
  photo: "A real photo is cropped around the face, never retouched.",
  signature: "We trim the paper around the signature and resize it.",
  document: "We find the card or page, straighten it and compress it.",
  image: "We crop to the shape and keep the important part in view.",
};

export function shapeOf(spec: Spec): { ratio: number; w?: number; h?: number } | null {
  const o = spec.output;
  if (o.width && o.height) return { ratio: o.width / o.height, w: o.width, h: o.height };
  return spec.ratio ? { ratio: spec.ratio } : null;
}

export function sampleFor(spec: Spec, samples: Sample[]): Sample | undefined {
  const own = samples.filter((s) => s.specs?.includes(spec.code));
  const pool = own.length ? own : samples.filter((s) => s.for === spec.kind && !s.specs);
  const shown = pool.filter((s) => !s.code.endsWith("_pdf") && !s.code.startsWith("statement_"));
  return shown.find((s) => (s.expect_for?.[spec.code] ?? s.expect) === "pass") ?? shown[0];
}

export function sampleSrc(s: Sample): string {
  return s.code.endsWith("_heic") ? `${s.url}?view=jpg` : s.url;
}

function Ruler({ side, label }: { side: "top" | "right"; label: string }) {
  const top = side === "top";
  return (
    <span aria-hidden className={`pointer-events-none absolute flex items-center justify-center
      ${top ? "inset-x-0 -top-5 h-4 border-x border-t border-dashed border-ink/60" : "inset-y-0 -right-5 w-4 border-y border-r border-dashed border-ink/60"}`}>
      <span className={`whitespace-nowrap rounded bg-ink px-1.5 py-0.5 text-[10px] font-bold leading-none text-white tabular ${top ? "-mt-4" : "translate-x-3 rotate-90"}`}>
        {label}
      </span>
    </span>
  );
}

/** Before and after, side by side. `after` crops the same picture to the spec's shape. */
export function BeforeAfter({ src, shape }: { src?: string; shape: ReturnType<typeof shapeOf> }) {
  const pic = (cls: string) => src
    ? <img src={src} alt="" className={`h-full w-full object-cover ${cls}`} />
    : <span className="grid h-full w-full place-items-center bg-paper text-sm font-bold text-muted">PDF</span>;
  return (
    <div className="grid grid-cols-2 items-end gap-6 sm:gap-8">
      <figure>
        <figcaption className="mb-3"><Badge tone="muted">Before</Badge></figcaption>
        <div className="aspect-[3/4] overflow-hidden rounded-xl bg-paper ring-1 ring-line">{pic("")}</div>
      </figure>
      <figure>
        <figcaption className="mb-3"><Badge tone="ok">After</Badge></figcaption>
        {shape ? (
          <div className={`relative ${shape.w ? "mr-5 mt-9" : ""}`} style={{ aspectRatio: String(shape.ratio) }} data-testid="after-crop">
            <div className="h-full w-full overflow-hidden rounded-md bg-white shadow-lg ring-1 ring-line">{pic("object-[50%_30%]")}</div>
            {shape.w && shape.h && <><Ruler side="top" label={`${shape.w} px`} /><Ruler side="right" label={`${shape.h} px`} /></>}
          </div>
        ) : (
          <div className="grid aspect-[3/4] place-items-center rounded-xl bg-white p-4 text-center text-sm text-muted ring-1 ring-line">
            Kept in its own shape, checked against the rule
          </div>
        )}
      </figure>
    </div>
  );
}

function SpecRow({ k, v }: { k: string; v?: string | null }) {
  if (!v) return null;
  return <div className="flex gap-2 py-1"><dt className="w-24 shrink-0 text-muted">{k}</dt><dd className="font-semibold tabular">{v}</dd></div>;
}

export function ChooseDocument({ specs, samples, open, onClose, start }: {
  specs: Spec[]; samples: Sample[]; open: boolean; onClose: () => void; start?: string;
}) {
  const [code, setCode] = useState(start ?? "");
  const [cat, setCat] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const boxRef = useRef<HTMLDivElement>(null);

  const groups = useMemo(() => GROUPS.map((g) => ({ c: g.category, short: g.short, list: specs.filter((s) => s.category === g.category) })).filter((g) => g.list.length), [specs]);
  const spec = specs.find((s) => s.code === code) ?? groups[0]?.list[0];

  const activeCat = cat ?? spec?.category;
  const q = query.trim().toLowerCase();
  const shown = q
    ? specs.filter((s) => `${s.name} ${s.code}`.toLowerCase().includes(q))
    : groups.find((g) => g.c === activeCat)?.list ?? [];

  useEffect(() => { if (start) { setCode(start); setCat(null); } }, [start]);
  useEffect(() => {
    if (!open) return;
    const before = document.activeElement as HTMLElement | null;
    document.body.style.overflow = "hidden";
    boxRef.current?.querySelector<HTMLElement>("[role=tab][aria-selected=true]")?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "Tab" && boxRef.current) { // keep focus inside the dialog
        const f = boxRef.current.querySelectorAll<HTMLElement>("a[href],button,input");
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    addEventListener("keydown", onKey);
    return () => { removeEventListener("keydown", onKey); document.body.style.overflow = ""; before?.focus(); };
  }, [open, onClose]);

  if (!open || !spec) return null;
  const sample = sampleFor(spec, samples);
  const o = spec.output;
  const size = o.width && o.height ? `${o.width} × ${o.height} px`
    : o.min_width && o.max_width ? `${o.min_width}–${o.max_width} px wide`
    : o.max_width ? `up to ${o.max_width} px wide` : o.min_side ? `card shape, ${o.min_side}+ px` : o.page ?? null;
  const kb = o.max_kb ? (o.min_kb && o.min_kb > 1 ? `${o.min_kb}–${o.max_kb} KB` : `up to ${o.max_kb} KB`) : null;
  const noun = KIND_NOUN[spec.kind] ?? "file";

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/50 sm:items-center sm:p-6" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={boxRef} role="dialog" aria-modal="true" aria-labelledby="choose-title" data-testid="choose-dialog"
        className="relative max-h-[92dvh] w-full max-w-5xl overflow-y-auto rounded-t-3xl bg-white p-5 shadow-2xl sm:rounded-3xl sm:p-10">
        <button type="button" onClick={onClose} aria-label="Close"
          className="absolute right-3 top-3 grid h-11 w-11 place-items-center rounded-full text-2xl text-muted hover:bg-paper">×</button>

        <div className="grid gap-8 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] md:gap-12">
          <div>
            <h2 id="choose-title" className="mb-5 text-3xl font-bold tracking-tight sm:text-4xl">Choose a document</h2>
            <div className="rounded-2xl bg-brand/5 p-4 ring-1 ring-brand/15 sm:p-5">
              <div role="tablist" aria-label="Document groups" className="flex flex-wrap gap-1.5">
                {groups.map((g) => {
                  const on = !q && g.c === activeCat;
                  return (
                    <button key={g.c} type="button" role="tab" aria-selected={on} data-testid={`choose-cat-${g.c}`}
                      onClick={() => { setQuery(""); setCat(g.c); }}
                      className={`min-h-10 rounded-full px-3 text-sm font-semibold transition ${on ? "bg-ink text-white" : "bg-white text-ink ring-1 ring-line hover:ring-ink/40"}`}>
                      {g.short} <span className={on ? "text-white/60" : "text-muted"}>{g.list.length}</span>
                    </button>
                  );
                })}
              </div>
              <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} data-testid="choose-search"
                placeholder="Search, e.g. PAN, passport" aria-label="Search documents"
                className="mt-3 min-h-11 w-full rounded-xl bg-white px-4 text-sm ring-1 ring-line outline-none focus:ring-2 focus:ring-brand-2" />
              <ul aria-label="Documents" data-testid="choose-list"
                className="mt-3 max-h-40 space-y-0.5 overflow-y-auto rounded-xl bg-white p-1.5 ring-1 ring-line">
                {shown.map((s) => (
                  <li key={s.code}>
                    <button type="button" aria-pressed={s.code === spec.code} onClick={() => setCode(s.code)} data-testid={`choose-option-${s.code}`}
                      className={`flex min-h-10 w-full items-center justify-between gap-3 rounded-lg px-3 text-left text-sm transition ${s.code === spec.code ? "bg-brand/10 font-semibold text-brand" : "hover:bg-paper"}`}>
                      <span>{s.name}{q && <span className="ml-2 text-xs font-normal text-muted">{groupByCategory(s.category)?.short}</span>}</span>
                      {s.code === spec.code && <span aria-hidden>✓</span>}
                    </button>
                  </li>
                ))}
                {!shown.length && <li className="px-3 py-4 text-sm text-muted">Nothing matches "{query}".</li>}
              </ul>

              <div className="mt-5 flex gap-4">
                <div className="hidden w-20 shrink-0 overflow-hidden rounded-lg bg-white ring-1 ring-line sm:block" style={{ aspectRatio: "3/4" }}>
                  {sample && <img src={sampleSrc(sample)} alt="" className="h-full w-full object-cover" />}
                </div>
                <div className="min-w-0 flex-1">
                  <h3 className="border-b border-line pb-2 text-xl font-bold">{spec.name}</h3>
                  <dl className="mt-2 text-sm">
                    <SpecRow k="Size" v={size} />
                    <SpecRow k="File size" v={kb} />
                    <SpecRow k="Format" v={o.format === "JPEG" ? "JPG" : o.format} />
                    <SpecRow k="Background" v={spec.background ? spec.background[0].toUpperCase() + spec.background.slice(1) : null} />
                    <SpecRow k="Price" v={rupees(spec.price_paise)} />
                  </dl>
                </div>
              </div>

              <Link to={`/s/${spec.code}`} data-testid="choose-upload"
                className="mt-5 flex min-h-14 w-full items-center justify-center rounded-full bg-brand px-6 text-base font-semibold text-white transition hover:bg-brand-2">
                {spec.check_only ? `Check my ${noun}` : `Upload ${noun}`}
              </Link>
            </div>
            <p className="mt-4 text-center text-sm text-muted">You see the check result before you pay.</p>
          </div>

          <div>
            <h3 className="mb-5 text-xl font-semibold tracking-tight sm:mt-3">{spec.name}: what you get</h3>
            <BeforeAfter src={sample && sampleSrc(sample)} shape={spec.check_only ? null : shapeOf(spec)} />
            <p className="mt-3 text-xs text-muted">Example with a made-up sample. {CAPTION[spec.kind] ?? CAPTION.image}</p>
            <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-line pt-4 text-sm">
              {spec.status === "verified" ? <Badge tone="ok">Rule checked {spec.checked_on}</Badge> : <Badge tone="muted">Our rule</Badge>}
              {spec.source_url && <a href={spec.source_url} target="_blank" rel="noreferrer" className="font-medium text-brand underline">Read the official rule</a>}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
