// Bulk order (V2): one CSV and many files, one order and one payment. Bad rows are listed; good rows go on.
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { ApiError, getSpecs, sendBulk, type BulkResult, type BulkRowError, type Spec } from "../shared/api";
import { rupees } from "../shared/format";
import { Button, Card, ErrorText, Notice, Shell } from "../shared/ui";
import { rememberOrder } from "../order/recent";

const MAX_ROWS = 50;

function template(specs: Spec[]): string {
  const pick = (kind: string, prefer: string) =>
    specs.find((s) => s.code === prefer) ?? specs.find((s) => s.kind === kind);
  const photo = pick("photo", "in_passport_photo")?.code ?? "in_passport_photo";
  const sig = pick("signature", "in_passport_signature")?.code ?? "in_passport_signature";
  const doc = pick("document", "id_certificate_pdf");
  const rows = [["file", "spec", "name", "size_limit_kb"], ["asha_photo.jpg", photo, "Asha", ""],
    ["asha_sign.jpg", sig, "Asha", ""]];
  if (doc) rows.push(["ravi_marksheet.pdf", doc.code, "Ravi", "200"]);
  return rows.map((r) => r.join(",")).join("\n") + "\n";
}

export function BulkPage() {
  const [specs, setSpecs] = useState<Spec[]>([]);
  const [csv, setCsv] = useState<File | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rowErrors, setRowErrors] = useState<BulkRowError[]>([]);
  const [result, setResult] = useState<BulkResult | null>(null);

  useEffect(() => { getSpecs().then(setSpecs).catch(() => setError("Could not load the specs.")); }, []);
  const csvHref = useMemo(() => `data:text/csv;charset=utf-8,${encodeURIComponent(template(specs))}`, [specs]);

  const submit = async () => {
    if (!csv || !files.length) return;
    setBusy(true);
    setError(null);
    setRowErrors([]);
    try {
      const r = await sendBulk(csv, files);
      rememberOrder({ id: r.id, code: r.code, token: r.token, name: `Bulk order (${r.added.length} files)` });
      setResult(r);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not send the files.");
      const d = e instanceof ApiError ? (e.detail as { errors?: BulkRowError[] } | undefined) : undefined;
      setRowErrors(d?.errors ?? []);
    } finally {
      setBusy(false);
    }
  };

  if (result) {
    const link = `/o/${result.id}?t=${encodeURIComponent(result.token)}`;
    return (
      <Shell>
        <h1 className="mb-2 text-xl font-bold">Order <span className="tabular">{result.code}</span> started</h1>
        <Notice tone="ok">{result.added.length} file{result.added.length > 1 ? "s" : ""} added. We are checking them now.</Notice>
        {result.errors.length > 0 && <RowErrors rows={result.errors} title="These rows were left out" />}
        {result.unused_files.length > 0 && (
          <p className="mt-3 text-sm text-muted">Files not named in the CSV, so not used: {result.unused_files.join(", ")}</p>
        )}
        <p className="mt-3 text-sm">If one file fails its check, you replace only that file on the order page. You pay once for all of them.</p>
        <Link to={link} data-testid="bulk-order"
          className="mt-4 inline-flex min-h-11 items-center rounded-xl bg-brand px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-2">
          Open the order
        </Link>
      </Shell>
    );
  }

  return (
    <Shell>
      <h1 className="mb-1 text-xl font-bold">Bulk order</h1>
      <p className="mb-5 text-sm text-muted">For a family, a class or an office: up to {MAX_ROWS} files in one order, one payment.</p>

      <Card className="mb-4">
        <h2 className="mb-2 font-semibold">1. Fill in the CSV</h2>
        <p className="mb-3 text-sm">One row per file. <b>file</b> is the file name, <b>spec</b> is the spec code below,
          <b> name</b> is the person (first name only), and <b>size_limit_kb</b> is for document PDFs.</p>
        <a href={csvHref} download="bulk-order.csv" className="text-sm font-semibold text-brand underline">Download a CSV template</a>
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer font-medium">Spec codes</summary>
          <ul className="mt-2 space-y-1">
            {specs.map((s) => <li key={s.code}><code className="rounded bg-paper px-1">{s.code}</code> · {s.name} · {rupees(s.price_paise)}</li>)}
          </ul>
        </details>
      </Card>

      <Card className="mb-4 space-y-3">
        <h2 className="font-semibold">2. Choose the CSV and the files</h2>
        <label className="block text-sm font-medium">CSV
          <input type="file" accept=".csv,text/csv" data-testid="bulk-csv" className="mt-1 block w-full text-sm"
            onChange={(e) => setCsv(e.target.files?.[0] ?? null)} />
        </label>
        <label className="block text-sm font-medium">Files (JPG, PNG, HEIC or PDF)
          <input type="file" multiple accept="image/jpeg,image/png,image/heic,.heic,application/pdf" data-testid="bulk-files"
            className="mt-1 block w-full text-sm" onChange={(e) => setFiles(Array.from(e.target.files ?? []))} />
        </label>
        {files.length > 0 && <p className="text-xs text-muted">{files.length} file{files.length > 1 ? "s" : ""} chosen{files.length > MAX_ROWS && ` · the limit is ${MAX_ROWS}`}</p>}
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-1" data-testid="bulk-consent" />
          <span>I am an adult with the right to send these files. They are used only for this order and deleted 24 hours
            after an unpaid order, or 7 days after delivery. This is a demo: do not send real documents.</span>
        </label>
        <ErrorText error={error} />
        {rowErrors.length > 0 && <RowErrors rows={rowErrors} title="Rows to fix" />}
        <Button busy={busy} disabled={!csv || !files.length || !consent || files.length > MAX_ROWS} onClick={submit} data-testid="bulk-send">
          Send and check
        </Button>
      </Card>
    </Shell>
  );
}

function RowErrors({ rows, title }: { rows: BulkRowError[]; title: string }) {
  return (
    <div className="mt-3">
      <h2 className="mb-1 text-sm font-semibold">{title}</h2>
      <div className="overflow-x-auto rounded-xl ring-1 ring-line">
        <table className="w-full bg-white text-sm" data-testid="bulk-errors">
          <thead className="bg-paper text-left text-xs text-muted"><tr><th className="p-2">Row</th><th className="p-2">File</th><th className="p-2">Problem</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.row}-${r.file}`} className="border-t border-line">
                <td className="p-2 tabular">{r.row}</td><td className="p-2 font-mono text-xs">{r.file || "—"}</td><td className="p-2">{r.error}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
