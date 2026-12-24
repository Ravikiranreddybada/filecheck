import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { SpecForm, splitValues } from "../checkout/SpecForm";
import { ApiError, addItem, deleteFiles, getOrder, getSpecs, zipUrl, type Order, type Spec } from "../shared/api";
import { ORDER_STATE_TEXT, rupees, stepOf, timeLeft } from "../shared/format";
import { Button, Card, ErrorText, Notice, Shell, Spinner, Stepper } from "../shared/ui";
import { useOrderEvents } from "../shared/live";
import { ItemCard } from "./ItemCard";
import { rememberOrder } from "./recent";

const MOVING = new Set(["checking", "in_review", "approved"]);

export function OrderPage() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const token = params.get("t") ?? "";
  const nav = useNavigate();
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);

  const load = useCallback(async () => {
    try {
      const o = await getOrder(id, token);
      setOrder(o);
      setError(null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setMissing(true);
      else setError((e as Error).message);
    }
  }, [id, token]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    if (order) rememberOrder({ id: order.id, code: order.code, token, name: order.items[0]?.spec.name ?? "Order" });
  }, [order?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Live updates (plan-ui-speed phase 3): the server says when to fetch again. Polling stays as the
  // fallback: every 2 s while work is moving and the stream is down, every 15 s as a safety net when it is up.
  const live$ = useOrderEvents(id, token, load);
  const moving = !!order && (order.state === "paid" || order.items.some((i) => MOVING.has(i.state)));
  useEffect(() => {
    if (!moving) return;
    const t = setInterval(load, live$.connected ? 15000 : 2000);
    return () => clearInterval(t);
  }, [moving, load, live$.connected]);

  // ?item=<id> in the link (from a message or the bulk page) scrolls to that file.
  const focusId = params.get("item");
  useEffect(() => {
    if (focusId && order) document.getElementById(`item-${focusId}`)?.scrollIntoView({ block: "center" });
  }, [focusId, !!order]); // eslint-disable-line react-hooks/exhaustive-deps

  if (missing) {
    return <Shell><h1 className="text-xl font-bold">Order not found</h1>
      <p className="mt-2 text-muted">The link may be incomplete. Open it again from your message, or <Link className="text-brand underline" to="/">start a new order</Link>.</p></Shell>;
  }
  if (!order) return <Shell><div className="py-16 text-center"><Spinner /></div><ErrorText error={error} /></Shell>;

  const live = order.items;
  const editable = order.state === "open" || order.state === "awaiting_payment";
  const canPay = order.state === "awaiting_payment";

  return (
    <Shell>
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-xl font-bold">Order <span className="tabular">{order.code}</span></h1>
        <span className="text-sm text-muted">{ORDER_STATE_TEXT[order.state]}</span>
      </div>
      <div className="mb-5"><Stepper at={stepOf(order.state, live)} /></div>

      {order.state === "expired" && <div className="mb-4"><Notice>This order expired after 24 hours without payment, and its files were deleted.</Notice></div>}
      {order.expires_at && editable && (
        <p className="mb-4 text-xs text-muted">Unpaid orders end in {timeLeft(order.expires_at)}. Keep this page's link to come back.</p>
      )}
      <ErrorText error={error} />

      {live.map((item) => (
        <ItemCard key={item.id} order={order} item={item} token={token} onOrder={setOrder}
          step={live$.steps[item.id]} focus={item.id === focusId}
          canRemove={editable && live.length > 1 && ["waiting_file", "needs_customer", "ready"].includes(item.state)} />
      ))}

      {editable && <AddPerson order={order} token={token} onAdded={load} />}

      {order.zip && (
        <Card className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold">All {order.zip.files} files in one ZIP</h2>
            <p className="text-xs text-muted">Named by number, person and spec · works until {new Date(order.zip.until).toLocaleDateString()}</p>
          </div>
          <a href={zipUrl(order.id, token)} data-testid="zip"
            className="inline-flex min-h-11 items-center rounded-xl bg-brand px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-2">
            Download ZIP
          </a>
        </Card>
      )}

      {(order.state === "complete" || order.state === "closed") && (
        <Notice tone="ok">All done. Download links work for 7 days after delivery. Then the files are deleted.</Notice>
      )}

      <DeleteFiles order={order} token={token} onOrder={setOrder} />

      {(editable || canPay) && (
        <div className="sticky bottom-0 -mx-4 mt-6 border-t border-line bg-white/95 px-4 py-3 backdrop-blur">
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-xs text-muted">{live.length} file{live.length > 1 ? "s" : ""} · one payment</p>
              <p className="text-lg font-bold tabular" data-testid="total">{rupees(order.total_paise)}</p>
            </div>
            <Button disabled={!canPay} data-testid="pay"
              onClick={() => nav(`/pay/${order.id}?t=${encodeURIComponent(token)}`)}>
              {canPay ? "Pay now" : "Pay opens when every file passes"}
            </Button>
          </div>
        </div>
      )}
    </Shell>
  );
}

function AddPerson({ order, token, onAdded }: { order: Order; token: string; onAdded: () => void }) {
  const [open, setOpen] = useState(false);
  const [specs, setSpecs] = useState<Spec[]>([]);
  const [code, setCode] = useState(order.items[0]?.spec.code ?? "");
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { if (open && !specs.length) getSpecs().then(setSpecs).catch(() => {}); }, [open, specs.length]);
  const spec = specs.find((s) => s.code === code);

  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} data-testid="add-person"
        className="mb-4 w-full rounded-[var(--radius-card)] border-2 border-dashed border-line p-4 text-sm font-semibold text-brand hover:border-brand-2">
        + Add another person or file (one payment for the family)
      </button>
    );
  }
  return (
    <Card className="mb-4">
      <h2 className="mb-3 font-semibold">Add another file</h2>
      <label className="mb-3 block text-sm">
        <span className="mb-1 block font-medium">What do you need?</span>
        <select value={code} onChange={(e) => { setCode(e.target.value); setValues({}); }} data-testid="add-spec"
          className="w-full rounded-xl border border-line bg-white px-3 py-2.5 text-base">
          {specs.map((s) => <option key={s.code} value={s.code}>{s.name} · {rupees(s.price_paise)}</option>)}
        </select>
      </label>
      {spec && <SpecForm fields={spec.form_fields} values={values} onChange={(n, v) => setValues((x) => ({ ...x, [n]: v }))} />}
      <div className="mt-3"><ErrorText error={error} /></div>
      <div className="mt-4 flex gap-2">
        <Button busy={busy} disabled={!spec} onClick={async () => {
          if (!spec) return;
          setBusy(true);
          setError(null);
          try {
            const { person, options } = splitValues(spec.form_fields, values);
            await addItem(order.id, token, spec.code, options, person);
            setOpen(false);
            onAdded();
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}>Add</Button>
        <Button tone="ghost" onClick={() => setOpen(false)}>Cancel</Button>
      </div>
    </Card>
  );
}

function DeleteFiles({ order, token, onOrder }: { order: Order; token: string; onOrder: (o: Order) => void }) {
  const [ask, setAsk] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (order.state === "paid" || order.state === "closed") return null;
  return (
    <div className="mt-6 text-sm">
      {!ask ? (
        <button type="button" className="text-bad underline" onClick={() => setAsk(true)}>Delete my files now</button>
      ) : (
        <div className="flex flex-wrap items-center gap-2 rounded-xl bg-bad-bg p-3">
          <span>Delete every file of this order from our server?</span>
          <Button tone="danger" onClick={async () => {
            try {
              const r = await deleteFiles(order.id, token);
              onOrder(r.order);
              setMsg(`${r.deleted} file(s) deleted.`);
              setAsk(false);
            } catch (e) {
              setError((e as Error).message);
            }
          }}>Yes, delete</Button>
          <Button tone="ghost" onClick={() => setAsk(false)}>No</Button>
        </div>
      )}
      {msg && <p className="mt-2 text-ok" role="status">{msg}</p>}
      <div className="mt-2"><ErrorText error={error} /></div>
    </div>
  );
}
