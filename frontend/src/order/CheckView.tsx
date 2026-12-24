import { useEffect } from "react";
import type { CheckRow } from "../shared/api";
import { ruleName } from "../shared/format";
import { CHECK_STEPS, stepIndex, useHeldStep } from "../shared/live";

/**
 * The screen while the server checks a file (docs/plan-ui-speed.md, phase 5): the real steps from the
 * live stream, a scan band over the photo the customer picked, and each step held for at least 600 ms.
 * When the check ends (`done`), the remaining steps tick through quickly and `onDone` reveals the result.
 */
export function CheckProgress({ kind, step, done, photo, onDone }: {
  kind: string;
  step?: string;
  done: boolean;
  photo?: string | null;
  onDone: () => void;
}) {
  const groups = CHECK_STEPS[kind] ?? CHECK_STEPS.document;
  const shown = useHeldStep(done ? groups.length : stepIndex(kind, step), done ? 250 : 600);
  useEffect(() => {
    if (!done || shown < groups.length) return;
    const t = setTimeout(onDone, 200);
    return () => clearTimeout(t);
  }, [done, shown, groups.length, onDone]);

  return (
    <div className="mt-4 flex flex-col gap-4 rounded-xl bg-paper p-4 sm:flex-row" data-testid="check-progress"
      data-step={groups[Math.min(shown, groups.length - 1)].label}>
      <div className="relative h-40 w-32 shrink-0 overflow-hidden rounded-lg bg-white ring-1 ring-line">
        {photo && <img src={photo} alt="" className="h-full w-full object-cover" onError={(e) => { e.currentTarget.style.display = "none"; }} />}
        <span aria-hidden className="scan-band absolute inset-x-0 h-10" />
      </div>
      <ol className="grid flex-1 content-center gap-2 text-sm" aria-live="polite">
        {groups.map((g, i) => (
          <li key={g.label} className="flex items-center gap-2" aria-current={i === shown ? "step" : undefined}>
            <span className={`grid h-5 w-5 shrink-0 place-items-center rounded-full text-[10px] font-bold transition-colors
              ${i < shown ? "bg-ok text-white" : i === shown ? "bg-brand text-white" : "bg-line text-muted"}`}>
              {i < shown ? "✓" : i + 1}
            </span>
            <span className={i === shown ? "font-semibold" : i < shown ? "text-ink" : "text-muted"}>{g.label}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

export type Overlay = { w: number; h: number; head_top_pct: number; head_bottom_pct: number };

/** The preview with rulers: where the head sits and how tall it is, from the server's own numbers. */
export function RuledPreview({ src, alt, overlay }: { src: string; alt: string; overlay: Overlay | null }) {
  return (
    <figure className="relative inline-block self-start">
      <img src={src} alt={alt} className="block max-h-72 w-auto rounded-lg ring-1 ring-line" data-testid="preview" />
      {overlay && (
        <>
          <svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox="0 0 100 100"
            preserveAspectRatio="none" aria-hidden data-testid="rulers">
            {[overlay.head_top_pct, overlay.head_bottom_pct].map((y) => (
              <line key={y} x1="0" x2="100" y1={y} y2={y} stroke="var(--color-accent)" strokeWidth="0.6"
                strokeDasharray="2 1.5" vectorEffect="non-scaling-stroke" />
            ))}
            <line x1="96" x2="96" y1={overlay.head_top_pct} y2={overlay.head_bottom_pct}
              stroke="var(--color-accent)" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
          </svg>
          <figcaption className="mt-1 text-xs text-muted tabular">
            {overlay.w}×{overlay.h} px · head {(overlay.head_bottom_pct - overlay.head_top_pct).toFixed(0)}% of the height
          </figcaption>
        </>
      )}
    </figure>
  );
}

/** Every check as a pill: green when it passed, red when not (the full list with numbers stays below). */
export function CheckPills({ checks }: { checks: CheckRow[] }) {
  const seen = new Map<string, boolean>();
  for (const c of checks) seen.set(c.rule, (seen.get(c.rule) ?? true) && c.passed);
  return (
    <ul className="mt-4 flex flex-wrap gap-1.5" data-testid="check-pills">
      {[...seen].map(([rule, passed]) => (
        <li key={rule} className={`rounded-full px-2.5 py-1 text-xs font-medium ${passed ? "bg-ok-bg text-ok" : "bg-bad-bg text-bad"}`}>
          <span aria-hidden>{passed ? "✓ " : "✕ "}</span>{ruleName(rule)}
          <span className="sr-only">{passed ? " passed" : " failed"}</span>
        </li>
      ))}
    </ul>
  );
}
