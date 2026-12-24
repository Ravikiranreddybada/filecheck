import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Link } from "react-router";
import { STEPS } from "./format";

type Tone = "primary" | "ghost" | "danger" | "light";

export function Button({ tone = "primary", busy, className = "", children, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { tone?: Tone; busy?: boolean }) {
  const tones: Record<Tone, string> = {
    primary: "bg-brand text-white hover:bg-brand-2 disabled:bg-muted/50",
    ghost: "bg-white text-brand ring-1 ring-line hover:ring-brand-2",
    danger: "bg-white text-bad ring-1 ring-bad/30 hover:bg-bad-bg",
    light: "bg-accent text-ink hover:brightness-95",
  };
  return (
    <button {...rest} disabled={rest.disabled || busy}
      className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold
        transition disabled:cursor-not-allowed ${tones[tone]} ${className}`}>
      {busy && <Spinner small />}
      {children}
    </button>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`rounded-[var(--radius-card)] bg-white p-5 ring-1 ring-line ${className}`}>{children}</section>;
}

export function Badge({ tone, children }: { tone: "ok" | "bad" | "warn" | "muted" | "brand"; children: ReactNode }) {
  const tones = {
    ok: "bg-ok-bg text-ok", bad: "bg-bad-bg text-bad", warn: "bg-warn-bg text-warn",
    muted: "bg-paper text-muted ring-1 ring-line", brand: "bg-brand/10 text-brand",
  };
  return <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${tones[tone]}`}>{children}</span>;
}

export function Spinner({ small }: { small?: boolean }) {
  return <span role="status" aria-label="Loading"
    className={`inline-block animate-spin rounded-full border-2 border-current border-r-transparent ${small ? "h-4 w-4" : "h-6 w-6"}`} />;
}

export function Notice({ tone = "warn", children }: { tone?: "warn" | "bad" | "ok" | "brand"; children: ReactNode }) {
  const tones = { warn: "bg-warn-bg text-warn", bad: "bg-bad-bg text-bad", ok: "bg-ok-bg text-ok", brand: "bg-brand/10 text-brand" };
  return <div role={tone === "bad" ? "alert" : undefined} className={`rounded-xl px-4 py-3 text-sm ${tones[tone]}`}>{children}</div>;
}

export function Stepper({ at }: { at: number }) {
  return (
    <ol className="flex items-center gap-1 text-xs sm:gap-2 sm:text-sm" aria-label="Order progress">
      {STEPS.map((s, i) => (
        <li key={s} className="flex flex-1 items-center gap-1 sm:gap-2" aria-current={i === at ? "step" : undefined}>
          <span className={`grid h-6 w-6 shrink-0 place-items-center rounded-full text-[11px] font-bold
            ${i < at ? "bg-ok text-white" : i === at ? "bg-brand text-white" : "bg-line text-muted"}`}>
            {i < at ? "✓" : i + 1}
          </span>
          <span className={`hidden truncate sm:inline ${i === at ? "font-semibold" : "text-muted"}`}>{s}</span>
          {i < STEPS.length - 1 && <span className="h-px flex-1 bg-line" />}
        </li>
      ))}
    </ol>
  );
}

export function Shell({ children, wide }: { children: ReactNode; wide?: boolean }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:rounded focus:bg-white focus:p-2">Skip to content</a>
      <header className="border-b border-line bg-white">
        <div className={`mx-auto flex items-center justify-between px-4 py-3 ${wide ? "max-w-6xl" : "max-w-3xl"}`}>
          <Link to="/" className="flex items-center gap-2 font-bold text-brand">
            <img src="/favicon.svg" alt="" className="h-7 w-7" /> FileCheck
          </Link>
          <span className="rounded-full bg-warn-bg px-2.5 py-1 text-[11px] font-semibold text-warn">Demo · test payments</span>
        </div>
      </header>
      <main id="main" className={`mx-auto w-full flex-1 px-4 py-6 ${wide ? "max-w-6xl" : "max-w-3xl"}`}>{children}</main>
      <footer className="border-t border-line bg-white py-5 text-center text-xs text-muted">
        A demo project. Do not upload real personal documents. Files are deleted 24 hours after an unpaid order,
        or 7 days after delivery.
      </footer>
    </div>
  );
}

export function ErrorText({ error }: { error: string | null }) {
  return error ? <Notice tone="bad">{error}</Notice> : null;
}
