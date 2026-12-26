import { Link } from "react-router";
import type { Sample, Spec } from "../shared/api";
import { outputLine, rupees } from "../shared/format";
import { sampleFor, sampleSrc, shapeOf } from "./ChooseDocument";
import { RuleBadges } from "./SpecCard";

type P = { specs: Spec[]; samples: Sample[] };

/** Photos and signatures: a thumbnail of the result, the pixel size and the price. */
export function PhotoGallery({ specs, samples }: P) {
  return (
    <ul className="grid gap-3 sm:grid-cols-2" data-testid="layout-gallery">
      {specs.map((s) => {
        const smp = sampleFor(s, samples);
        const shape = s.check_only ? null : shapeOf(s);
        return (
          <li key={s.code}>
            <Link to={`/s/${s.code}`} data-testid={`spec-${s.code}`}
              className="flex h-full gap-4 rounded-[var(--radius-card)] bg-white p-3 ring-1 ring-line transition hover:ring-brand-2">
              <span className="grid h-24 w-20 shrink-0 place-items-center rounded-lg bg-paper">
                <span className="block max-h-full max-w-full overflow-hidden rounded bg-white shadow ring-1 ring-line"
                  style={{ aspectRatio: String(shape?.ratio ?? 3 / 4), height: shape && shape.ratio > 1 ? undefined : "100%", width: shape && shape.ratio > 1 ? "100%" : undefined }}>
                  {smp ? <img src={sampleSrc(smp)} alt="" className="h-full w-full object-cover object-[50%_30%]" />
                    : <span className="grid h-full w-full place-items-center text-xs font-bold text-muted">PDF</span>}
                </span>
              </span>
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="font-semibold leading-snug">{s.name}</span>
                <span className="mt-1 text-sm text-muted tabular">{outputLine(s.output)}</span>
                <span className="mt-auto flex flex-wrap items-center gap-1.5 pt-2">
                  <span className="font-bold text-brand tabular">{rupees(s.price_paise)}</span>
                  <RuleBadges s={s} />
                </span>
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

/** Card art: each tile is drawn in the shape of the card, so the size is visible at a glance. */
export function CardArtGrid({ specs }: P) {
  return (
    <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3" data-testid="layout-cardgrid">
      {specs.map((s) => (
        <li key={s.code}>
          <Link to={`/s/${s.code}`} data-testid={`spec-${s.code}`} className="group block rounded-2xl bg-white p-3 ring-1 ring-line transition hover:ring-brand-2">
            <span className="grid h-44 place-items-center rounded-xl bg-paper p-3">
              {(() => {
                const sh = shapeOf(s); const r = sh?.ratio ?? 1.586;
                return (
                  <span className="relative flex items-end overflow-hidden rounded-xl bg-gradient-to-br from-brand to-brand-2 p-3 text-white shadow-md"
                    style={{ aspectRatio: String(r), height: r >= 1 ? undefined : "100%", width: r >= 1 ? `min(100%, ${r * 8.5}rem)` : undefined, maxHeight: "100%" }}>
                    <span aria-hidden className="absolute -right-4 -top-4 h-14 w-14 rounded-full bg-accent/80" />
                    <span className="relative text-xs font-bold tabular">{sh?.w ? `${sh.w} × ${sh.h} px` : "your photo"}</span>
                  </span>
                );
              })()}
            </span>
            <span className="mt-3 block font-semibold leading-snug">{s.name}</span>
            <span className="block text-sm text-muted tabular">{outputLine(s.output)}</span>
            <span className="mt-2 flex flex-wrap items-center gap-1.5">
              <span className="font-bold text-brand tabular">{rupees(s.price_paise)}</span>
              <RuleBadges s={s} />
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** PDFs: full-width rows that say what is checked. */
export function PdfChecklist({ specs }: P) {
  return (
    <ul className="space-y-3" data-testid="layout-checklist">
      {specs.map((s) => (
        <li key={s.code}>
          <Link to={`/s/${s.code}`} data-testid={`spec-${s.code}`}
            className="flex min-h-14 items-center gap-4 rounded-[var(--radius-card)] bg-white p-4 ring-1 ring-line transition hover:ring-brand-2">
            <span aria-hidden className="grid h-12 w-10 shrink-0 place-items-center rounded bg-bad-bg text-[11px] font-bold text-bad">PDF</span>
            <span className="min-w-0 flex-1">
              <span className="block font-semibold">{s.name}</span>
              <span className="block text-sm text-muted tabular">{outputLine(s.output)}</span>
              <span className="mt-1 flex flex-wrap gap-1.5"><RuleBadges s={s} /></span>
            </span>
            <span className="shrink-0 font-bold text-brand tabular">{rupees(s.price_paise)}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
