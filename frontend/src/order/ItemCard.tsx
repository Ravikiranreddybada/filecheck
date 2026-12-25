import { useCallback, useEffect, useState } from "react";
import { Dropzone } from "../checkout/Dropzone";
import { SampleGallery } from "../checkout/SampleGallery";
import {
  confirmFields, downloadUrl, previewUrl, removeItem, sendSample, type Order, type OrderItem,
} from "../shared/api";
import { ITEM_STATE_TEXT, outputLine, rupees, ruleName } from "../shared/format";
import { Badge, Button, Card, ErrorText, Notice } from "../shared/ui";
import { useUpload } from "../shared/useUpload";
import { CheckPills, CheckProgress, RuledPreview } from "./CheckView";

const FIELD_NAMES: Record<string, string> = { name: "Full name", dob: "Date of birth", number: "Document number" };

function tone(i: OrderItem): "ok" | "bad" | "warn" | "muted" | "brand" {
  if (i.state === "delivered" || i.state === "ready" || i.state === "approved") return "ok";
  if (i.state === "needs_customer") return "bad";
  if (i.state === "checking" || i.state === "in_review") return "brand";
  return "muted";
}

export function ItemCard({ order, item, token, canRemove, onOrder, step, focus }: {
  order: Order;
  item: OrderItem;
  token: string;
  canRemove: boolean;
  onOrder: (o: Order) => void;
  step?: string; // the server's current check step, from the live stream
  focus?: boolean; // ?item= in the link: scroll here
}) {
  const [busy, setBusy] = useState(false);
  const up = useUpload();
  const [error, setError] = useState<string | null>(null);
  const [values, setValues] = useState<Record<string, string>>(item.fields);
  useEffect(() => setValues(item.fields), [item.fields]);
  // The checking screen stays up until its steps finish showing, even if the server was faster.
  const [checkingView, setCheckingView] = useState(item.state === "checking");
  useEffect(() => { if (item.state === "checking") setCheckingView(true); }, [item.state]);
  const endCheckingView = useCallback(() => setCheckingView(false), []);

  async function run(fn: () => Promise<Order>) {
    setBusy(true);
    setError(null);
    try {
      onOrder(await fn());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  // Retake: a passed file can still be swapped before payment (the server allows uploads on "ready").
  const [retake, setRetake] = useState(false);
  useEffect(() => { if (item.state !== "ready") setRetake(false); }, [item.state]);
  const canRetake = item.state === "ready" && (order.state === "open" || order.state === "awaiting_payment");
  const wantsFile = item.state === "waiting_file" || (item.state === "needs_customer" && item.waiting_for === "file")
    || (retake && canRetake);
  const wantsFields = item.state === "needs_customer" && item.waiting_for === "fields";
  const failed = item.checks.filter((c) => !c.passed);
  const previewVersion = item.checks.map((c) => c.rule + c.measured).join("|").slice(0, 80) + item.state;

  return (
    <Card className={`mb-4 ${focus ? "ring-2 ring-brand-2" : ""}`}>
      <div data-testid={`item-${item.number}`} data-state={item.state} id={`item-${item.id}`}>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h2 className="font-semibold">
              {order.items.length > 1 && <span className="text-muted">#{item.number} · </span>}
              {item.spec.name}{item.label && <span className="text-muted"> · {item.label}</span>}
            </h2>
            <p className="text-xs text-muted tabular">{outputLine(item.spec.output)} · {rupees(item.price_paise)}</p>
          </div>
          {/* While the steps are still showing, don't give the result away early. */}
          <Badge tone={checkingView ? "brand" : tone(item)}>{ITEM_STATE_TEXT[checkingView ? "checking" : item.state]}</Badge>
        </div>

        {item.state === "needs_customer" && item.reason && (
          <div className="mt-3"><Notice tone={wantsFields ? "brand" : "bad"}><b>{wantsFields ? "One more step: " : "Please fix: "}</b>{item.reason}</Notice></div>
        )}

        {checkingView && (
          <CheckProgress kind={item.spec.kind} step={step} done={item.state !== "checking"}
            photo={up.localUrl} onDone={endCheckingView} />
        )}

        {item.has_preview && !wantsFile && !checkingView && (
          <div className="mt-4 flex flex-col gap-4 sm:flex-row">
            <RuledPreview src={previewUrl(order.id, token, item.id, previewVersion)} alt={`Preview of ${item.spec.name}`}
              overlay={item.overlay} />
            <p className="text-xs text-muted sm:max-w-48">
              A small preview with a watermark. The full file is ready after payment and the staff check.
            </p>
          </div>
        )}

        {wantsFields && (
          <form className="mt-4 grid gap-3" onSubmit={(e) => {
            e.preventDefault();
            run(() => confirmFields(order.id, token, item.id, values));
          }}>
            <p className="text-sm">We read these details from your document. Correct anything that is wrong.</p>
            {item.spec.fields.map((f) => (
              <label key={f} className="block text-sm">
                <span className="mb-1 block font-medium">{FIELD_NAMES[f] ?? f}</span>
                <input name={f} value={values[f] ?? ""} onChange={(e) => setValues((v) => ({ ...v, [f]: e.target.value }))}
                  className="w-full rounded-xl border border-line px-3 py-2.5 text-base" required autoComplete="off" />
              </label>
            ))}
            <div><Button type="submit" busy={busy}>These details are right</Button></div>
          </form>
        )}

        {wantsFile && (
          <div className="mt-4 grid grid-cols-1 gap-4">
            <Dropzone accept={item.spec.accept} busy={busy} kind={item.spec.kind}
              progress={up.progress} onCancel={up.cancel}
              label={item.state === "needs_customer" ? "Upload a new file" : undefined}
              onFile={(f) => run(() => up.send(order.id, token, item.id, f, item.spec))} />
            <SampleGallery kind={item.spec.kind} spec={item.spec.code} disabled={busy}
              onPick={(c) => run(() => sendSample(order.id, token, item.id, c))} />
          </div>
        )}

        {canRetake && !retake && !checkingView && (
          <div className="mt-3">
            <Button tone="ghost" onClick={() => setRetake(true)} data-testid="retake">Use another {item.spec.kind === "photo" ? "photo" : "file"}</Button>
          </div>
        )}

        {item.state === "in_review" && (
          <div className="mt-4">
            <Notice tone="brand">A staff member checks every file before it goes out. You can close this page: the link
              stays the same.</Notice>
            {item.staff_offline && <div className="mt-2"><Notice>Staff are offline. Try a sample file to see the full flow.</Notice></div>}
          </div>
        )}

        {item.state === "delivered" && item.downloadable && (
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <a href={downloadUrl(order.id, token, item.id)} data-testid="download"
              className="inline-flex min-h-11 items-center rounded-xl bg-ok px-5 text-sm font-semibold text-white">Download your file</a>
            {item.download_until && <span className="text-xs text-muted">Works until {new Date(item.download_until).toLocaleDateString()}</span>}
          </div>
        )}
        {item.state === "refunded" && <div className="mt-3"><Notice>This item was refunded. The money goes back in test mode.</Notice></div>}

        {item.checks.length > 0 && !checkingView && <CheckPills checks={item.checks} />}
        {item.checks.length > 0 && !checkingView && (
          <details className="mt-4 text-sm" open={failed.length > 0 && item.state === "needs_customer"}>
            <summary className="cursor-pointer select-none font-medium text-brand">
              {failed.length ? `${failed.length} check(s) failed` : `All ${item.checks.length} checks passed`}
            </summary>
            <ul className="mt-2 divide-y divide-line rounded-xl ring-1 ring-line">
              {item.checks.map((c, i) => (
                <li key={`${c.stage}-${c.rule}-${i}`} className="flex items-start justify-between gap-3 px-3 py-2">
                  <span>
                    <span className={c.passed ? "text-ok" : "text-bad"} aria-hidden>{c.passed ? "✓" : "✕"}</span>{" "}
                    {ruleName(c.rule)}{c.stage === "output" && <span className="text-muted"> (result)</span>}
                    {!c.passed && c.message && <span className="block text-xs text-bad">{c.message}</span>}
                  </span>
                  <span className="shrink-0 text-xs text-muted tabular">{c.measured}</span>
                </li>
              ))}
            </ul>
          </details>
        )}

        <div className="mt-3"><ErrorText error={error} /></div>
        {canRemove && (
          <div className="mt-3 text-right">
            <button type="button" className="text-sm text-bad underline" disabled={busy}
              onClick={() => run(() => removeItem(order.id, token, item.id))}>Remove this file</button>
          </div>
        )}
      </div>
    </Card>
  );
}
