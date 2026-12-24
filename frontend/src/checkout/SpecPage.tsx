import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { createOrder, getOrder, getSpecs, sendSample, type Spec } from "../shared/api";
import { useUpload } from "../shared/useUpload";
import { KIND_NOUN, acceptWords, outputLine, rupees } from "../shared/format";
import { Badge, Card, ErrorText, Notice, Shell, Spinner } from "../shared/ui";
import { rememberOrder } from "../order/recent";
import { Dropzone } from "./Dropzone";
import { Faq, HowItWorks, StickyUpload } from "./Explain";
import { SampleGallery } from "./SampleGallery";
import { SpecForm, splitValues } from "./SpecForm";

export function SpecPage() {
  const { code = "" } = useParams();
  const nav = useNavigate();
  const [spec, setSpec] = useState<Spec | null | undefined>(undefined);
  const [values, setValues] = useState<Record<string, string>>({});
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const up = useUpload();
  const [error, setError] = useState<string | null>(null);
  const drop = useRef<HTMLDivElement>(null);

  useEffect(() => {
    getSpecs().then((all) => setSpec(all.find((s) => s.code === code) ?? null)).catch((e: Error) => setError(e.message));
  }, [code]);

  async function start(send: (id: string, token: string, itemId: string) => Promise<unknown>) {
    if (!spec) return;
    if (!consent) {
      setError("Please tick the box to agree to the notice first.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { person, options } = splitValues(spec.form_fields, values);
      const made = await createOrder(spec.code, options, person);
      rememberOrder({ id: made.id, code: made.code, token: made.token, name: spec.name });
      const order = await getOrder(made.id, made.token);
      try {
        await send(made.id, made.token, order.items[0].id);
      } finally {
        // ?item= so a refresh or a shared link opens the same file (plan-ui-speed phase 5)
        nav(`/o/${made.id}?t=${encodeURIComponent(made.token)}&item=${order.items[0].id}`);
      }
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  if (spec === undefined) return <Shell><div className="py-16 text-center"><Spinner /></div><ErrorText error={error} /></Shell>;
  if (spec === null) {
    return <Shell><h1 className="text-xl font-bold">This spec is not available</h1>
      <p className="mt-2"><Link className="text-brand underline" to="/">See all specs</Link></p></Shell>;
  }

  const o = spec.output;
  const noun = KIND_NOUN[spec.kind] ?? "file";

  return (
    <Shell>
      <nav className="mb-3 text-sm"><Link to="/" className="text-brand">All specs</Link> <span className="text-muted">/ {spec.name}</span></nav>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">{spec.name}</h1>
          <p className="mt-1 text-muted tabular">{outputLine(o)}</p>
          <p className="mt-1 text-sm">
            {spec.check_only ? "Checked against the official rules in seconds, before you pay."
              : `Sized to the official rule in seconds, checked by staff before delivery.`}
          </p>
        </div>
        <p className="text-2xl font-bold text-brand tabular">{rupees(spec.price_paise)}</p>
      </div>

      {spec.check_only && (
        <div className="mb-4"><Notice>
          The UK rules say the photo must not be cropped or changed by software. We check your photo against the
          rules and convert HEIC to JPG. We change nothing else.
        </Notice></div>
      )}

      <Card className="mb-5">
        <SpecForm fields={spec.form_fields} values={values} onChange={(n, v) => setValues((x) => ({ ...x, [n]: v }))} />
        <label className="mt-4 flex items-start gap-3 rounded-xl bg-paper p-3 text-sm">
          <input type="checkbox" className="mt-0.5 h-5 w-5 accent-[var(--color-brand)]" checked={consent}
            onChange={(e) => setConsent(e.target.checked)} data-testid="consent" />
          <span>
            I am an adult and agree that FileCheck uses this file only to make my order. It is never used to train
            AI. It is deleted 24 hours after an unpaid order, or 7 days after delivery, or when I press “Delete my
            files”. <b>This is a demo: do not upload real ID documents.</b>
          </span>
        </label>
        <div className="mt-4" ref={drop}>
          <Dropzone accept={spec.accept} busy={busy} disabled={!consent} kind={spec.kind}
            progress={up.progress} onCancel={up.cancel}
            label={consent ? `Drag and drop your ${noun} here` : "Tick the box above to upload"}
            onFile={(f) => start((id, t, item) => up.send(id, t, item, f, spec))} />
        </div>
        <div className="mt-3"><ErrorText error={error} /></div>
        <div className="mt-5 border-t border-line pt-4">
          <SampleGallery kind={spec.kind} disabled={busy || !consent}
            onPick={(c) => start((id, t, item) => sendSample(id, t, item, c))} />
        </div>
      </Card>

      <Card>
        <h2 className="mb-3 font-semibold">The rules we check</h2>
        <table className="w-full text-sm">
          <tbody className="[&_td]:py-2 [&_th]:py-2 [&_th]:pr-4 [&_th]:text-left [&_th]:font-medium [&_th]:text-muted [&_tr]:border-b [&_tr]:border-line">
            {o.width && o.height && <tr><th>Pixel size</th><td className="tabular">{o.width} × {o.height} px</td></tr>}
            {o.max_width && <tr><th>Width</th><td className="tabular">up to {o.max_width} px</td></tr>}
            {o.page && <tr><th>Page</th><td>{o.page}, one PDF</td></tr>}
            {o.format && <tr><th>Format</th><td>{o.format === "JPEG" ? "JPG" : o.format}</td></tr>}
            {o.max_kb && <tr><th>File size</th><td className="tabular">{o.min_kb && o.min_kb > 1 ? `${o.min_kb} to ${o.max_kb} KB` : `up to ${o.max_kb} KB`}</td></tr>}
            <tr><th>We accept</th><td>{acceptWords(spec.accept)}</td></tr>
            {spec.kind === "photo" && <tr><th>We may</th><td>{spec.check_only ? "Change the format only" : "Crop, resize and compress. Never the face or the background."}</td></tr>}
            <tr><th>Source</th><td>
              {spec.source_url
                ? <a className="break-all text-brand underline" href={spec.source_url} target="_blank" rel="noreferrer noopener">Official document</a>
                : "Our own rule"}
              {" "}{spec.status === "verified" ? <Badge tone="ok">checked {spec.checked_on}</Badge> : <Badge tone="muted">{spec.status.replace("_", " ")}</Badge>}
            </td></tr>
          </tbody>
        </table>
        {spec.kind === "photo" && (
          <ul className="mt-4 grid gap-1 text-sm text-muted sm:grid-cols-2">
            <li>• Face the camera, mouth closed, eyes open</li>
            <li>• Plain white or light wall behind you</li>
            <li>• Even daylight, no shadows on the face</li>
            <li>• No glasses glare, ears visible</li>
          </ul>
        )}
      </Card>

      <Card className="mt-5">
        <h2 className="mb-3 font-semibold">How it works</h2>
        <HowItWorks />
      </Card>
      <Faq className="mt-5 mb-20 sm:mb-0" />
      <StickyUpload target={drop} label={`Upload your ${noun}`} />
    </Shell>
  );
}
