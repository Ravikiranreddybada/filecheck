import { useEffect, useState } from "react";
import { getSamples, type Sample } from "../shared/api";
import { Badge } from "../shared/ui";

/** Made-up sample files (pattern P4). The server reads the sample itself, so a visitor cannot mark a file as a sample. */
export function SampleGallery({ kind, disabled, onPick }: { kind: string; disabled?: boolean; onPick: (code: string) => void }) {
  const [samples, setSamples] = useState<Sample[]>([]);
  useEffect(() => {
    getSamples().then((s) => setSamples(s.filter((x) => x.for === kind))).catch(() => setSamples([]));
  }, [kind]);
  if (!samples.length) return null;
  return (
    <div>
      <h3 className="mb-1 text-sm font-semibold">No file at hand? Try a sample</h3>
      <p className="mb-3 text-xs text-muted">Made-up people and documents, marked SPECIMEN. Some are made to fail, so you can see the fix messages.</p>
      <ul className="flex gap-3 overflow-x-auto pb-2">
        {samples.map((s) => (
          <li key={s.code} className="w-28 shrink-0">
            <button type="button" disabled={disabled} onClick={() => onPick(s.code)} data-testid={`sample-${s.code}`}
              className="block w-full rounded-xl bg-white p-1.5 text-left ring-1 ring-line hover:ring-brand-2 disabled:opacity-50">
              {s.url.endsWith("_pdf") || s.code.endsWith("_pdf")
                ? <span className="grid aspect-[3/4] w-full place-items-center rounded-lg bg-paper text-xs font-bold text-muted">PDF</span>
                : <img src={s.url} alt="" loading="lazy" className="aspect-[3/4] w-full rounded-lg bg-paper object-cover" />}
              <span className="mt-1 block truncate text-xs font-medium">{s.title}</span>
              <span className="mt-0.5 block">
                <Badge tone={s.expect === "pass" ? "ok" : s.expect === "fail" ? "bad" : "warn"}>
                  {s.expect === "pass" ? "passes" : s.expect === "fail" ? "fails" : "needs staff"}
                </Badge>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
