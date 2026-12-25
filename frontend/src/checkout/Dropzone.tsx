import { useRef, useState, type DragEvent } from "react";
import type { UploadProgress } from "../shared/api";
import { acceptAttr, acceptWords } from "../shared/format";

const KB = (n: number) => (n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)} MB` : `${Math.round(n / 1000)} KB`);

/** Drag and drop, or choose. On touch screens a second button opens the camera (pattern P2, P9).
 *  While a file goes up it shows a real progress bar with Cancel (docs/plan-ui-speed.md, phase 2). */
export function Dropzone({ accept, disabled, busy, label, kind = "photo", progress, onCancel, onFile }: {
  accept: string[];
  disabled?: boolean;
  busy?: boolean;
  label?: string;
  kind?: string;
  progress?: UploadProgress | null;
  onCancel?: () => void;
  onFile: (f: File) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const camera = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const noun = kind === "document" ? "document" : kind === "signature" ? "signature" : kind === "image" ? "image" : "photo";
  const off = disabled || busy || !!progress;

  function drop(e: DragEvent) {
    e.preventDefault();
    setOver(false);
    if (off) return;
    const f = e.dataTransfer.files?.[0];
    if (f) onFile(f);
  }
  const pick = (e: React.ChangeEvent<HTMLInputElement>) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = ""; };

  return (
    <div
      onDragOver={(e) => { e.preventDefault(); if (!off) setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={drop}
      className={`relative rounded-[var(--radius-card)] border-2 border-dashed p-6 text-center transition
        ${over ? "border-brand-2 bg-brand/5" : "border-line bg-white"} ${disabled ? "opacity-60" : ""}`}>
      <input ref={input} type="file" className="sr-only" accept={acceptAttr(accept)} disabled={off}
        data-testid="file-input" aria-label={label ?? `Choose a ${noun}`} onChange={pick} />
      <input ref={camera} type="file" className="sr-only" accept="image/*" capture={kind === "document" ? "environment" : "user"}
        disabled={off} data-testid="camera-input" aria-label={`Take a ${noun} with the camera`} tabIndex={-1} onChange={pick} />
      {progress ? <Progress p={progress} onCancel={onCancel} /> : (
        <>
          <svg aria-hidden viewBox="0 0 24 24" className="mx-auto mb-2 h-9 w-9 text-brand-2" fill="none" stroke="currentColor" strokeWidth="1.8">
            <path d="M12 16V4m0 0l-4 4m4-4l4 4M4 16v3a1 1 0 001 1h14a1 1 0 001-1v-3" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <p className="font-semibold">{busy ? "Working…" : label ?? `Drag and drop your ${noun} here`}</p>
          <p className="mt-1 text-sm text-muted">{acceptWords(accept)}. Up to 15 MB.</p>
          <div className="mt-4 flex flex-wrap justify-center gap-3">
            <button type="button" disabled={off} onClick={() => input.current?.click()}
              className="inline-flex min-h-12 items-center rounded-full bg-brand px-6 text-sm font-semibold text-white hover:bg-brand-2 disabled:bg-muted/50">
              Upload {noun}
            </button>
            {kind !== "signature" && (
              <button type="button" disabled={off} onClick={() => camera.current?.click()} data-testid="take-photo"
                className="hidden min-h-12 items-center rounded-full border border-brand px-6 text-sm font-semibold text-brand pointer-coarse:inline-flex disabled:opacity-50">
                Take {kind === "document" ? "a picture" : "photo"}
              </button>
            )}
          </div>
        </>
      )}
    </div>
  );
}

function Progress({ p, onCancel }: { p: UploadProgress; onCancel?: () => void }) {
  const pct = p.total ? Math.min(100, Math.round((p.loaded / p.total) * 100)) : 0;
  const text = p.phase === "preparing" ? "Getting your file ready…"
    : p.phase === "uploading" ? `Uploading… ${pct}%` : "Uploaded. Starting the check…";
  return (
    <div className="py-2" data-testid="upload-progress" data-phase={p.phase} role="status" aria-live="polite">
      <p className="font-semibold">{text}</p>
      <div className="mx-auto mt-3 h-2 max-w-sm overflow-hidden rounded-full bg-line" role="progressbar"
        aria-valuemin={0} aria-valuemax={100} aria-valuenow={p.phase === "uploading" ? pct : p.phase === "checking" ? 100 : 0}>
        <div className={`h-full rounded-full bg-brand-2 transition-[width] duration-200 ${p.phase === "preparing" ? "w-1/4 animate-pulse" : ""}`}
          style={p.phase === "preparing" ? undefined : { width: `${p.phase === "checking" ? 100 : pct}%` }} />
      </div>
      {p.phase === "uploading" && <p className="mt-2 text-xs text-muted tabular">{KB(p.loaded)} of {KB(p.total)}</p>}
      {p.phase !== "checking" && onCancel && (
        <button type="button" onClick={onCancel} className="mt-3 text-sm text-muted underline">Cancel</button>
      )}
    </div>
  );
}
