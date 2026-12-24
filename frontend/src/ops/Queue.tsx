// The review queue: a list by SLA deadline, and the item detail with original vs output and keyboard actions.
import { Fragment, useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../shared/api";
import type { ItemState } from "../shared/api";
import { ITEM_STATE_TEXT, ruleName } from "../shared/format";
import { Badge, Button, Card, ErrorText, Notice, Spinner } from "../shared/ui";
import type { Me } from "./OpsApp";

export type Row = {
  item_id: string; order_id: string; order_code: string; channel: string; spec: string; kind: string;
  state: ItemState; order_state: string; reason: string; needs_staff_check: boolean; sla_step: string;
  sla_deadline: string | null; seconds_left: number | null; claimed_by: string | null; is_sample: boolean;
};

type FileRow = { id: string; kind: string; mime: string; size_bytes: number; sha256: string; is_sample: boolean;
  deleted: boolean; url: string | null };
type Detail = Row & {
  label: string; options: Record<string, unknown>;
  files: FileRow[];
  checks: { run: number; stage: string; rule: string; passed: boolean; measured: string; message: string }[];
  extractions: { provider: string; confidence: number; values: Record<string, string> }[];
  events: { at: string; item: boolean; from: string; to: string; actor: string; note: string }[];
  decisions: { at: string; action: string; by: string; reason: string; by_auto: boolean; score: number | null }[];
};

const FILTERS = [["in_review", "To review"], ["all", "All open"], ["needs_customer", "Waiting on customer"],
  ["checking", "Checking"]] as const;

export function sla(seconds: number | null): { text: string; tone: "ok" | "warn" | "bad" | "muted" } {
  if (seconds === null) return { text: "no deadline", tone: "muted" };
  const m = Math.round(seconds / 60);
  if (m < 0) return { text: `${-m} min late`, tone: "bad" };
  return { text: `${m} min left`, tone: m <= 10 ? "warn" : "ok" };
}

function typing(e: KeyboardEvent) {
  return !!(e.target as HTMLElement | null)?.closest?.("input, textarea, select") || e.metaKey || e.ctrlKey || e.altKey;
}

export function QueuePage({ me }: { me: Me }) {
  const [filter, setFilter] = useState<string>("in_review");
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cursor, setCursor] = useState(0);
  const [selected, setSelected] = useState<string | null>(() => new URLSearchParams(window.location.search).get("item"));

  const load = useCallback(() => {
    api<Row[]>(`/api/ops/queue?state=${filter}`).then((r) => { setRows(r); setError(null); })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load the queue."));
  }, [filter]);

  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [load]);

  // J/K move through the list, Enter opens. Action keys live in the detail panel.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!rows?.length || typing(e)) return;
      if (e.key === "j") setCursor((i) => Math.min(i + 1, rows.length - 1));
      else if (e.key === "k") setCursor((i) => Math.max(i - 1, 0));
      else if (e.key === "Enter") setSelected(rows[Math.min(cursor, rows.length - 1)].item_id);
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [rows, cursor]);

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(300px,400px)_1fr]">
      <div className="space-y-3">
        <div className="flex flex-wrap gap-1" role="tablist" aria-label="Queue filter">
          {FILTERS.map(([k, label]) => (
            <button key={k} role="tab" aria-selected={filter === k} onClick={() => { setFilter(k); setCursor(0); }}
              className={`rounded-lg px-3 py-1.5 text-sm ${filter === k ? "bg-brand text-white" : "bg-white ring-1 ring-line"}`}>
              {label}
            </button>
          ))}
        </div>
        <ErrorText error={error} />
        {rows === null ? <Spinner /> : rows.length === 0 ? (
          <Card><p className="text-sm text-muted">Nothing here. New items show up within 5 seconds.</p></Card>
        ) : (
          <ul className="space-y-2" data-testid="queue">
            {rows.map((r, i) => {
              const s = sla(r.seconds_left);
              return (
                <li key={r.item_id}>
                  <button onClick={() => { setCursor(i); setSelected(r.item_id); }} data-testid={`row-${r.order_code}`}
                    className={`w-full rounded-xl bg-white p-3 text-left ring-1 transition
                      ${selected === r.item_id ? "ring-2 ring-brand" : i === cursor ? "ring-brand-2" : "ring-line"}`}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-sm font-semibold">{r.order_code}</span>
                      <Badge tone={s.tone}>{s.text}</Badge>
                    </div>
                    <div className="mt-1 text-sm">{r.spec}</div>
                    <div className="mt-1 flex flex-wrap gap-1 text-xs">
                      <Badge tone="muted">{ITEM_STATE_TEXT[r.state] ?? r.state}</Badge>
                      <Badge tone="muted">{r.channel}</Badge>
                      {r.is_sample && <Badge tone="brand">sample</Badge>}
                      {r.needs_staff_check && <Badge tone="warn">staff check</Badge>}
                      {r.claimed_by && <Badge tone="muted">claimed</Badge>}
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        <p className="text-xs text-muted">Keys: J / K move, Enter opens, A approve, R reject, D redo checks.</p>
      </div>
      <div>
        {selected ? <ItemPanel key={selected} id={selected} me={me} onDone={() => { setSelected(null); load(); }} /> : (
          <Card><p className="text-sm text-muted">Pick an item to review it.</p></Card>
        )}
      </div>
    </div>
  );
}

type Action = "claim" | "approve" | "reject" | "redo" | "refund";

function ItemPanel({ id, me, onDone }: { id: string; me: Me; onDone: () => void }) {
  const [d, setD] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<Action | null>(null);
  const [reason, setReason] = useState("");

  const load = useCallback(() => {
    api<Detail>(`/api/ops/items/${id}`).then(setD)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load the item."));
  }, [id]);
  useEffect(load, [load]);

  const act = useCallback(async (action: Action) => {
    if ((action === "reject" || action === "refund") && !reason.trim()) {
      setError("Write a reason first. The customer sees it.");
      return;
    }
    setBusy(action);
    setError(null);
    try {
      await api(`/api/ops/items/${id}/${action}`, { method: "POST", json: { reason } });
      if (action === "claim") load();
      else onDone();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    } finally {
      setBusy(null);
    }
  }, [id, reason, load, onDone]);

  useEffect(() => {
    const keys: Record<string, Action> = { a: "approve", r: "reject", d: "redo" };
    const onKey = (e: KeyboardEvent) => {
      const k = keys[e.key];
      if (!k || typing(e)) return;
      e.preventDefault();
      void act(k);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [act]);

  if (!d) return error ? <ErrorText error={error} /> : <Spinner />;

  const original = d.files.find((f) => f.kind === "original");
  // File kinds (backend/app/models.py File.kind): original, preview, final, inbox.
  const latest = (kind: string) => [...d.files].reverse().find((f) => f.kind === kind && !f.deleted);
  const output = latest("final") ?? latest("preview");
  const lastRun = Math.max(0, ...d.checks.map((c) => c.run));
  const checks = d.checks.filter((c) => c.run === lastRun);
  const failed = checks.filter((c) => !c.passed);
  const s = sla(d.seconds_left);
  const canReview = d.state === "in_review";

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center gap-2" data-testid="item-panel">
        <h2 className="text-lg font-bold">{d.order_code} · {d.spec}</h2>
        <Badge tone={s.tone}>{s.text}</Badge>
        <Badge tone="muted">{ITEM_STATE_TEXT[d.state] ?? d.state}</Badge>
        {d.label && <Badge tone="muted">{d.label}</Badge>}
      </div>
      {d.reason && <Notice>{d.reason}</Notice>}

      <div className="grid gap-3 sm:grid-cols-2">
        <Figure title="Original" file={original} />
        <Figure title="Output" file={output} />
      </div>

      <section>
        <h3 className="mb-2 text-sm font-semibold">Checks (run {lastRun}) · {failed.length} failed</h3>
        <ul className="grid gap-1 text-sm sm:grid-cols-2">
          {checks.map((c, i) => (
            <li key={i} className="flex gap-2">
              <span className={c.passed ? "text-ok" : "text-bad"} aria-label={c.passed ? "passed" : "failed"}>{c.passed ? "✓" : "✗"}</span>
              <span><b>{ruleName(c.rule)}</b>{c.measured && <span className="text-muted"> · {c.measured}</span>}
                {!c.passed && c.message && <span className="block text-xs text-bad">{c.message}</span>}</span>
            </li>
          ))}
        </ul>
      </section>

      {d.extractions.length > 0 && (
        <section>
          <h3 className="mb-2 text-sm font-semibold">Read from the document</h3>
          {d.extractions.slice(-1).map((x, i) => (
            <dl key={i} className="grid grid-cols-[auto_1fr] gap-x-4 text-sm">
              {Object.entries(x.values).map(([k, v]) => (
                <Fragment key={k}><dt className="text-muted">{k}</dt><dd>{v}</dd></Fragment>
              ))}
              <dt className="text-muted">confidence</dt><dd>{Math.round(x.confidence * 100)}% ({x.provider})</dd>
            </dl>
          ))}
        </section>
      )}

      <section className="space-y-2">
        <label className="block text-sm font-medium">Reason (needed to reject or refund; the customer sees it)
          <input value={reason} onChange={(e) => setReason(e.target.value)} data-testid="reason"
            className="mt-1 w-full rounded-lg border border-line px-3 py-2" placeholder="e.g. Your face is not in the middle." />
        </label>
        <ErrorText error={error} />
        <div className="flex flex-wrap gap-2">
          {!d.claimed_by && <Button tone="ghost" busy={busy === "claim"} onClick={() => act("claim")}>Claim</Button>}
          <Button busy={busy === "approve"} disabled={!canReview} onClick={() => act("approve")} data-testid="approve">Approve (A)</Button>
          <Button tone="danger" busy={busy === "reject"} disabled={!canReview} onClick={() => act("reject")} data-testid="reject">Reject (R)</Button>
          <Button tone="ghost" busy={busy === "redo"} onClick={() => act("redo")}>Redo checks (D)</Button>
          {me.role === "admin" && <Button tone="danger" busy={busy === "refund"} onClick={() => act("refund")}>Refund item</Button>}
        </div>
      </section>

      <details className="text-sm">
        <summary className="cursor-pointer font-semibold">History ({d.events.filter((e) => e.item).length + d.decisions.length})</summary>
        <ul className="mt-2 space-y-1 text-xs text-muted">
          {d.decisions.map((x, i) => <li key={`d${i}`}>{new Date(x.at).toLocaleString()} · {x.by_auto ? "auto " : ""}{x.action}{x.score != null && ` · score ${x.score.toFixed(0)}`}{x.reason && ` · ${x.reason}`}</li>)}
          {d.events.filter((e) => e.item).map((e, i) => (
            <li key={`e${i}`}>{new Date(e.at).toLocaleString()} · {e.from || "—"} → {e.to} · {e.actor}{e.note && ` · ${e.note}`}</li>
          ))}
        </ul>
      </details>
    </Card>
  );
}

function Figure({ title, file }: { title: string; file?: FileRow }) {
  return (
    <figure className="rounded-xl bg-paper p-2 ring-1 ring-line">
      <figcaption className="mb-1 flex justify-between text-xs text-muted">
        <span className="font-semibold">{title}</span>
        {file && <span>{(file.size_bytes / 1024).toFixed(1)} KB · {file.mime.split("/")[1]}</span>}
      </figcaption>
      {!file ? <p className="p-6 text-center text-xs text-muted">None yet</p>
        : file.deleted || !file.url ? <p className="p-6 text-center text-xs text-muted">Deleted</p>
        : file.mime.startsWith("image/") ? <img src={file.url} alt={title} className="mx-auto max-h-80 object-contain" />
        : <a href={file.url} target="_blank" rel="noreferrer" className="block p-6 text-center text-sm text-brand underline">Open {file.mime.split("/")[1]}</a>}
    </figure>
  );
}
