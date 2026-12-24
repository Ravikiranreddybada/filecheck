// Alerts, failed jobs (admin) and specs pages of the ops dashboard.
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../shared/api";
import { rupees } from "../shared/format";
import { Badge, Button, Card, ErrorText, Spinner } from "../shared/ui";
import type { Me } from "./OpsApp";

function useList<T>(path: string) {
  const [rows, setRows] = useState<T[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api<T[]>(path).then((r) => { setRows(r); setError(null); })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load."));
  }, [path]);
  useEffect(load, [load]);
  return { rows, error, setError, load };
}

async function post(path: string, json: unknown, onErr: (m: string) => void, then: () => void) {
  try {
    await api(path, { method: "POST", json });
    then();
  } catch (e) {
    onErr(e instanceof ApiError ? e.message : "That did not work.");
  }
}

type Alert = { id: string; type: string; message: string; first_seen: string; solved: boolean; order_id: string | null };

export function AlertsPage({ me }: { me: Me }) {
  const [all, setAll] = useState(false);
  const { rows, error, setError, load } = useList<Alert>(`/api/ops/alerts?open_only=${!all}`);
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-bold">Alerts</h1>
        <label className="text-sm"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> show solved</label>
      </div>
      <ErrorText error={error} />
      {rows === null ? <Spinner /> : rows.length === 0 ? <Card><p className="text-sm text-muted">No alerts.</p></Card> : (
        <ul className="space-y-2">
          {rows.map((a) => (
            <li key={a.id}>
              <Card className="flex flex-wrap items-center gap-3 p-3!">
                <Badge tone={a.solved ? "muted" : a.type === "sla_late" || a.type === "disk" ? "bad" : "warn"}>{a.type}</Badge>
                <span className="flex-1 text-sm">{a.message}</span>
                <span className="text-xs text-muted">{new Date(a.first_seen).toLocaleString()}</span>
                {!a.solved && me.role !== "demo" && (
                  <Button tone="ghost" onClick={() => post(`/api/ops/alerts/${a.id}/solve`, {}, setError, load)}>Solved</Button>
                )}
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

type Job = { id: number; kind: string; queue: string; attempts: number; error: string; finished_at: string | null };

export function JobsPage() {
  const { rows, error, setError, load } = useList<Job>("/api/ops/jobs/failed");
  return (
    <div className="space-y-3">
      <h1 className="text-xl font-bold">Failed jobs</h1>
      <ErrorText error={error} />
      {rows === null ? <Spinner /> : rows.length === 0 ? <Card><p className="text-sm text-muted">No failed jobs.</p></Card> : (
        <ul className="space-y-2">
          {rows.map((j) => (
            <li key={j.id}>
              <Card className="space-y-2 p-3!">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-sm">#{j.id} {j.kind}</span>
                  <Badge tone="muted">{j.queue}</Badge>
                  <Badge tone="bad">{j.attempts} tries</Badge>
                  <Button tone="ghost" className="ml-auto" onClick={() => post(`/api/ops/jobs/${j.id}/retry`, {}, setError, load)}>Retry</Button>
                </div>
                <pre className="max-h-32 overflow-auto rounded bg-paper p-2 text-xs">{j.error}</pre>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

type SpecRow = { id: string; code: string; version: number; name: string; status: string; sellable: boolean;
  checked_on: string; source_url: string; price_paise: number };

export function SpecsPage({ me }: { me: Me }) {
  const { rows, error, setError, load } = useList<SpecRow>("/api/ops/specs");
  const verify = (s: SpecRow) => post(`/api/ops/specs/${s.id}/status`,
    { status: "verified", checked_on: new Date().toISOString().slice(0, 10) }, setError, load);
  return (
    <div className="space-y-3">
      <h1 className="text-xl font-bold">Specs</h1>
      <p className="text-sm text-muted">Only verified specs are sold. Open the official page, compare the rules, then mark it verified.</p>
      <ErrorText error={error} />
      {rows === null ? <Spinner /> : (
        <div className="overflow-x-auto rounded-xl ring-1 ring-line">
          <table className="w-full bg-white text-sm">
            <thead className="bg-paper text-left text-xs text-muted">
              <tr><th className="p-2">Spec</th><th className="p-2">Status</th><th className="p-2">Checked</th><th className="p-2">Price</th><th className="p-2" /></tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.id} className="border-t border-line">
                  <td className="p-2"><b>{s.name}</b><div className="font-mono text-xs text-muted">{s.code} v{s.version}</div></td>
                  <td className="p-2"><Badge tone={s.sellable ? "ok" : "warn"}>{s.status}</Badge></td>
                  <td className="p-2 text-xs">{s.checked_on || "—"}{s.source_url && <> · <a className="text-brand underline" href={s.source_url} target="_blank" rel="noreferrer">official</a></>}</td>
                  <td className="p-2">{rupees(s.price_paise)}</td>
                  <td className="p-2 text-right">
                    {me.role === "admin" && s.status !== "verified" && <Button tone="ghost" onClick={() => verify(s)}>Mark verified</Button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
