// V2 ops pages: analytics with the SLA CSV, and auto-approve (the admin switch and the random audit).
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api, ApiError } from "../shared/api";
import { ruleName } from "../shared/format";
import { Badge, Button, Card, ErrorText, Notice, Spinner } from "../shared/ui";
import type { Me } from "./OpsApp";

type Step = { count: number; median_s: number | null; p90_s: number | null };
type MsStep = { count: number; median_ms: number | null; p90_ms: number | null };
const ms = (x: number | null) => (x == null ? "—" : x >= 1000 ? `${(x / 1000).toFixed(2)} s` : `${Math.round(x)} ms`);
type Analytics = {
  days: number; orders: number; items: number; delivered: number; no_human: number; no_human_share: number | null;
  late_items: number; late_share: number | null; samples_only: boolean;
  orders_per_day: { day: string; web: number; whatsapp: number; total: number }[];
  channels: Record<string, number>;
  steps: Record<string, Step>;
  processing: Record<string, MsStep>;
  failure_reasons: { rule: string; items: number }[];
  staff_reject_reasons: { reason: string; items: number }[];
  auto: { approved: number; to_staff: number; shadow: number;
    shadow_compare: { compared: number; agree: number; agree_share: number | null;
      would_approve_staff_sent_back: number; would_send_staff_approved: number } };
  audits: { asked: number; ok: number; bad: number; open: number };
};

const pct = (x: number | null) => (x == null ? "—" : `${Math.round(x * 100)}%`);
const dur = (s: number | null) => (s == null ? "—" : s < 120 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`);

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <Card className="p-4!">
      <p className="text-xs text-muted">{label}</p>
      <p className="text-2xl font-bold tabular">{value}</p>
      {note && <p className="text-xs text-muted">{note}</p>}
    </Card>
  );
}

/** One series, one hue: bars from the baseline, rounded data end, 2px gap, a tooltip on each bar. */
function PerDay({ rows }: { rows: Analytics["orders_per_day"] }) {
  const max = Math.max(1, ...rows.map((r) => r.total));
  return (
    <figure>
      <div className="flex h-40 items-end gap-[2px] border-b border-line" role="img"
        aria-label={`Orders per day, highest ${max}. The table below has every value.`}>
        {rows.map((r) => (
          <div key={r.day} className="group relative flex h-full flex-1 items-end"
            title={`${r.day}: ${r.total} order(s) · web ${r.web} · WhatsApp ${r.whatsapp}`}>
            <div className="w-full rounded-t-[4px] bg-brand group-hover:bg-brand-2"
              style={{ height: `${(r.total / max) * 100}%`, minHeight: r.total ? 2 : 0 }} />
          </div>
        ))}
      </div>
      <figcaption className="mt-1 flex justify-between text-xs text-muted">
        <span>{rows[0]?.day}</span><span>max {max} / day</span><span>{rows[rows.length - 1]?.day}</span>
      </figcaption>
      <details className="mt-2 text-xs">
        <summary className="cursor-pointer">Table view</summary>
        <table className="mt-1 w-full"><thead><tr className="text-left text-muted"><th>Day</th><th>Web</th><th>WhatsApp</th><th>Total</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.day}><td>{r.day}</td><td>{r.web}</td><td>{r.whatsapp}</td><td>{r.total}</td></tr>)}</tbody></table>
      </details>
    </figure>
  );
}

export function AnalyticsPage({ me }: { me: Me }) {
  const [days, setDays] = useState(14);
  const [a, setA] = useState<Analytics | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setA(null);
    api<Analytics>(`/api/ops/analytics?days=${days}`).then(setA)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load."));
  }, [days]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-bold">Analytics</h1>
        <label className="text-sm">Range{" "}
          <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="rounded-lg border border-line px-2 py-1" data-testid="days">
            {[1, 7, 14, 30, 90].map((d) => <option key={d} value={d}>Last {d} day{d > 1 ? "s" : ""}</option>)}
          </select>
        </label>
        <a className="ml-auto text-sm font-semibold text-brand underline" href={`/api/ops/analytics.csv?days=${days}`} data-testid="csv">
          Download SLA CSV ({days} day{days > 1 ? "s" : ""})
        </a>
      </div>
      {me.role === "demo" && <Notice tone="brand">Sample orders only.</Notice>}
      <ErrorText error={error} />
      {!a ? <Spinner /> : (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            <Tile label="Orders" value={String(a.orders)} note={`web ${a.channels.web ?? 0} · WhatsApp ${a.channels.whatsapp ?? 0}`} />
            <Tile label="Delivered with no staff work" value={pct(a.no_human_share)} note={`${a.no_human} of ${a.delivered} delivered`} />
            <Tile label="Late items" value={String(a.late_items)} note={`${pct(a.late_share)} of ${a.items} items`} />
            <Tile label="Paid to delivered (median)" value={dur(a.steps["Paid to delivered"].median_s)} note={`p90 ${dur(a.steps["Paid to delivered"].p90_s)}`} />
          </div>
          <Card><h2 className="mb-3 font-semibold">Orders per day</h2><PerDay rows={a.orders_per_day} /></Card>
          <div className="grid gap-4 md:grid-cols-2">
            <Card>
              <h2 className="mb-2 font-semibold">Time per step</h2>
              <table className="w-full text-sm" data-testid="steps"><thead><tr className="text-left text-xs text-muted"><th>Step</th><th>Items</th><th>Median</th><th>p90</th></tr></thead>
                <tbody>{Object.entries(a.steps).map(([k, s]) => (
                  <tr key={k} className="border-t border-line"><td className="py-1">{k}</td><td>{s.count}</td><td>{dur(s.median_s)}</td><td>{dur(s.p90_s)}</td></tr>))}</tbody></table>
            </Card>
            <Card>
              <h2 className="mb-2 font-semibold">File check, per step (server)</h2>
              {Object.keys(a.processing).length === 0 ? <p className="text-sm text-muted">No timed file checks yet.</p> : (
                <table className="w-full text-sm" data-testid="processing"><thead><tr className="text-left text-xs text-muted"><th>Step</th><th>Files</th><th>Median</th><th>p90</th></tr></thead>
                  <tbody>{Object.entries(a.processing).map(([k, s]) => (
                    <tr key={k} className="border-t border-line"><td className="py-1">{k.replace("_", " ")}</td><td>{s.count}</td><td className="tabular">{ms(s.median_ms)}</td><td className="tabular">{ms(s.p90_ms)}</td></tr>))}</tbody></table>
              )}
            </Card>
            <Card>
              <h2 className="mb-2 font-semibold">Why files failed</h2>
              {a.failure_reasons.length === 0 ? <p className="text-sm text-muted">No failed checks.</p> : (
                <ul className="space-y-1 text-sm">{a.failure_reasons.map((r) => (
                  <li key={r.rule} className="flex justify-between border-t border-line pt-1"><span>{ruleName(r.rule)}</span><b className="tabular">{r.items}</b></li>))}</ul>
              )}
              {a.staff_reject_reasons.length > 0 && (
                <><h3 className="mt-3 text-sm font-semibold">Staff send-back reasons</h3>
                  <ul className="text-sm">{a.staff_reject_reasons.map((r) => <li key={r.reason}>{r.items} × {r.reason}</li>)}</ul></>
              )}
            </Card>
          </div>
          <Card>
            <h2 className="mb-2 font-semibold">Auto-approve</h2>
            <p className="text-sm">{a.auto.approved} approved with no staff · {a.auto.to_staff} sent to staff · {a.auto.shadow} shadow records
              · audits {a.audits.ok} ok, {a.audits.bad} bad, {a.audits.open} open</p>
            {a.auto.shadow_compare.compared > 0 && (
              <p className="mt-1 text-sm" data-testid="shadow">Shadow vs staff: {a.auto.shadow_compare.agree} of {a.auto.shadow_compare.compared} agree ({pct(a.auto.shadow_compare.agree_share)}).{" "}
                {a.auto.shadow_compare.would_approve_staff_sent_back > 0
                  ? <Badge tone="bad">{a.auto.shadow_compare.would_approve_staff_sent_back} would have approved a file staff sent back</Badge>
                  : <Badge tone="ok">none would have approved a file staff sent back</Badge>}
              </p>
            )}
            <Link to="/ops/auto" className="mt-2 inline-block text-sm text-brand underline">Settings and audits</Link>
          </Card>
        </>
      )}
    </div>
  );
}

type AutoState = { mode: "off" | "shadow" | "on"; limit: number; modes: string[]; audit_percent: number };
type AuditRow = { item_id: string; order_code: string; spec: string; score: number | null; is_sample: boolean };

const MODE_TEXT: Record<string, string> = {
  off: "Off: staff review every file.",
  shadow: "Shadow: the system records what it would do; staff still decide. Compare on the Analytics page.",
  on: "On: files that pass every hard check and reach the limit go out with no staff action.",
};

export function AutoPage({ me }: { me: Me }) {
  const [s, setS] = useState<AutoState | null>(null);
  const [limit, setLimit] = useState("");
  const [audits, setAudits] = useState<AuditRow[] | null>(null);
  const [reason, setReason] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api<AutoState>("/api/ops/auto").then((x) => { setS(x); setLimit(String(x.limit)); }).catch(() => setError("Could not load."));
    api<AuditRow[]>("/api/ops/audits").then(setAudits).catch(() => setError("Could not load the audits."));
  }, []);
  useEffect(load, [load]);

  const save = async (mode: string) => {
    setBusy(true);
    setError(null);
    try {
      await api("/api/ops/auto", { method: "POST", json: { mode, limit: Number(limit) } });
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    } finally {
      setBusy(false);
    }
  };
  const verdict = async (id: string, ok: boolean) => {
    setError(null);
    try {
      await api(`/api/ops/items/${id}/audit`, { method: "POST", json: { ok, reason: reason[id] ?? "" } });
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That did not work.");
    }
  };

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold">Auto-approve</h1>
      <ErrorText error={error} />
      {!s ? <Spinner /> : (
        <Card className="space-y-3">
          <p className="text-sm">Now: <Badge tone={s.mode === "on" ? "ok" : s.mode === "shadow" ? "brand" : "muted"}>{s.mode}</Badge>{" "}
            limit <b data-testid="auto-limit">{s.limit}</b> · {s.audit_percent}% of auto-approved files also get a staff audit.</p>
          <p className="text-sm text-muted">{MODE_TEXT[s.mode]} Hard checks always come first: one failed check stops auto-approve, whatever the score.</p>
          {me.role === "admin" ? (
            <div className="flex flex-wrap items-end gap-2">
              <label className="text-sm">Limit (0–100)
                <input value={limit} onChange={(e) => setLimit(e.target.value)} inputMode="decimal"
                  className="mt-1 block w-24 rounded-lg border border-line px-2 py-1.5" data-testid="limit-input" />
              </label>
              {(["off", "shadow", "on"] as const).map((m) => (
                <Button key={m} tone={m === "off" ? "danger" : m === s.mode ? "primary" : "ghost"} busy={busy}
                  onClick={() => save(m)} data-testid={`mode-${m}`}>{m === "off" ? "Turn off now" : `Set ${m}`}</Button>
              ))}
            </div>
          ) : <p className="text-xs text-muted">Only an admin can change this.</p>}
          <p className="text-xs text-muted">The limit was chosen with <code>python -m app.cli calibrate</code> on the labelled set; see docs/auto-approve.md.</p>
        </Card>
      )}
      <Card>
        <h2 className="mb-2 font-semibold">Open audits</h2>
        {audits === null ? <Spinner /> : audits.length === 0 ? <p className="text-sm text-muted">No open audits.</p> : (
          <ul className="space-y-2" data-testid="audits">
            {audits.map((r) => (
              <li key={r.item_id} className="flex flex-wrap items-center gap-2 border-t border-line pt-2 text-sm">
                <span className="font-mono">{r.order_code}</span><span>{r.spec}</span>
                {r.score != null && <Badge tone="muted">score {r.score.toFixed(0)}</Badge>}
                <Link to={`/ops?item=${r.item_id}`} className="text-brand underline">open</Link>
                <input placeholder="What is wrong (for a bad audit)" value={reason[r.item_id] ?? ""}
                  onChange={(e) => setReason((x) => ({ ...x, [r.item_id]: e.target.value }))}
                  className="min-w-48 flex-1 rounded-lg border border-line px-2 py-1" />
                <Button tone="ghost" onClick={() => verdict(r.item_id, true)}>Good</Button>
                <Button tone="danger" onClick={() => verdict(r.item_id, false)}>Bad</Button>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
