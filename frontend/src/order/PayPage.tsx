import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { fakePay, getOrder, startPay, type Checkout, type Order } from "../shared/api";
import { outputLine, rupees } from "../shared/format";
import { Button, Card, ErrorText, Notice, Shell, Spinner } from "../shared/ui";

declare global {
  interface Window { Razorpay?: new (o: Record<string, unknown>) => { open: () => void } }
}

function loadRazorpay(): Promise<void> {
  if (window.Razorpay) return Promise.resolve();
  return new Promise((ok, bad) => {
    const s = document.createElement("script");
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.onload = () => ok();
    s.onerror = () => bad(new Error("The payment window could not load. Check your connection and try again."));
    document.body.appendChild(s);
  });
}

/** One pay page for web and WhatsApp (plan 7.5). The browser's "success" never marks an order paid: the webhook does. */
export function PayPage() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const token = params.get("t") ?? "";
  const nav = useNavigate();
  const [order, setOrder] = useState<Order | null>(null);
  const [checkout, setCheckout] = useState<Checkout | null>(null);
  const [busy, setBusy] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [step, setStep] = useState<1 | 2>(1); // 1: check what you get, 2: pay (plan-ui-speed phase 5)
  const [error, setError] = useState<string | null>(null);
  const back = `/o/${id}?t=${encodeURIComponent(token)}`;

  useEffect(() => {
    getOrder(id, token).then(setOrder).catch((e: Error) => setError(e.message));
  }, [id, token]);

  useEffect(() => {
    if (!order || (order.state !== "awaiting_payment" && order.state !== "expired")) return;
    startPay(id, token).then(setCheckout).catch((e: Error) => setError(e.message));
  }, [order?.state]); // eslint-disable-line react-hooks/exhaustive-deps

  // After paying, wait for the webhook to move the order, then go back to the order page.
  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(async () => {
      const o = await getOrder(id, token).catch(() => null);
      if (o && o.state === "paid") nav(back);
    }, 1500);
    return () => clearInterval(t);
  }, [waiting]); // eslint-disable-line react-hooks/exhaustive-deps

  async function fake(result: "pay" | "fail") {
    setBusy(true);
    setError(null);
    try {
      await fakePay(id, token, result);
      if (result === "pay") setWaiting(true);
      else setError("The test payment failed. Nothing was charged. You can try again.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function razorpay() {
    if (!checkout || !order) return;
    setBusy(true);
    setError(null);
    try {
      await loadRazorpay();
      const rz = new window.Razorpay!({
        key: checkout.key_id, order_id: checkout.order_id, amount: checkout.amount, currency: checkout.currency,
        name: checkout.name, description: `Order ${order.code}`,
        handler: () => setWaiting(true),
        modal: { ondismiss: () => setBusy(false) },
        theme: { color: "#0f3d3e" },
      });
      rz.open();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  if (!order) return <Shell><div className="py-16 text-center"><Spinner /></div><ErrorText error={error} /></Shell>;
  if (order.state === "paid" || order.state === "complete" || order.state === "closed") {
    return <Shell><Notice tone="ok">This order is paid. <Link to={back} className="underline">Go to your order</Link>.</Notice></Shell>;
  }
  if (order.state === "open") {
    return <Shell><Notice>Some files still need your action before payment. <Link to={back} className="underline">Go back to your order</Link>.</Notice></Shell>;
  }

  return (
    <Shell>
      <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted" data-testid="pay-step">Step {step} of 2</p>
      <h1 className="mb-4 text-xl font-bold">
        {step === 1 ? "Check your order" : "Pay"} <span className="tabular text-muted">{order.code}</span>
      </h1>
      <Card className="mb-4">
        <ul className="divide-y divide-line text-sm">
          {order.items.map((i) => (
            <li key={i.id} className="flex justify-between gap-3 py-2">
              <span>
                {i.spec.name}{i.label && <span className="text-muted"> · {i.label}</span>}
                {step === 1 && <span className="block text-xs text-muted tabular">{outputLine(i.spec.output)} · checked by staff before delivery</span>}
              </span>
              <span className="tabular">{rupees(i.price_paise)}</span>
            </li>
          ))}
          <li className="flex justify-between py-2 text-base font-bold"><span>Total</span><span className="tabular" data-testid="pay-total">{rupees(order.total_paise)}</span></li>
        </ul>
      </Card>
      {step === 1 ? (
        <>
          <ul className="mb-4 grid gap-1 text-sm text-muted">
            <li>✓ A staff member checks every file before it is delivered.</li>
            <li>✓ If a file is rejected after payment, you get a new upload or a refund.</li>
            <li>✓ Files are deleted 7 days after delivery, or sooner on request.</li>
          </ul>
          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={() => setStep(2)} data-testid="to-pay">Continue to payment</Button>
            <Link to={back} className="text-sm text-brand underline">Back to the order</Link>
          </div>
        </>
      ) : (<>
      <Notice>Test mode: no real money moves. {checkout?.provider === "fake" && "This demo uses a fake payment provider shaped like Razorpay."}</Notice>
      <div className="mt-4"><ErrorText error={error} /></div>

      {waiting ? (
        <div className="mt-6 flex items-center gap-3 text-sm" role="status"><Spinner small /> Waiting for the payment confirmation…</div>
      ) : checkout?.provider === "razorpay" ? (
        <div className="mt-6"><Button busy={busy} onClick={razorpay} className="w-full sm:w-auto">Pay {rupees(order.total_paise)} (UPI, card)</Button></div>
      ) : checkout ? (
        <div className="mt-6 flex flex-wrap gap-3">
          <Button busy={busy} onClick={() => fake("pay")} data-testid="fake-pay">Pay {rupees(order.total_paise)} (test)</Button>
          <Button tone="ghost" disabled={busy} onClick={() => fake("fail")} data-testid="fake-fail">Make the payment fail</Button>
        </div>
      ) : (
        <div className="mt-6"><Spinner /></div>
      )}
      <p className="mt-6 text-sm">
        <button type="button" className="text-brand underline" onClick={() => setStep(1)} disabled={busy || waiting}>Back</button>
      </p>
      </>)}
    </Shell>
  );
}
