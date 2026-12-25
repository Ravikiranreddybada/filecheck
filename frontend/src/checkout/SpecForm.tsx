import type { FormField } from "../shared/api";

/** A form built from the spec record (plan: "Add a spec. The form changes with no code change."). */
export function SpecForm({ fields, values, onChange }: {
  fields: FormField[];
  values: Record<string, string>;
  onChange: (name: string, value: string) => void;
}) {
  if (!fields.length) return null;
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {fields.map((f) => (
        <label key={f.name} className="block text-sm">
          <span className="mb-1 block font-medium">{f.label}{f.required ? " *" : ""}</span>
          {f.type === "select" ? (
            <select value={values[f.name] ?? String(f.default ?? "")} required={f.required}
              onChange={(e) => onChange(f.name, e.target.value)} name={f.name}
              className="w-full rounded-xl border border-line bg-white px-3 py-2.5 text-base">
              {(f.options ?? []).map((o) => (
                <option key={String(o)} value={String(o)}>{f.option_labels?.[String(o)] ?? (f.name === "size_limit_kb" ? kbLabel(Number(o)) : String(o))}</option>
              ))}
            </select>
          ) : (
            <input value={values[f.name] ?? ""} maxLength={f.max_length} required={f.required} name={f.name}
              onChange={(e) => onChange(f.name, e.target.value)} autoComplete="off"
              className="w-full rounded-xl border border-line bg-white px-3 py-2.5 text-base" />
          )}
        </label>
      ))}
    </div>
  );
}

function kbLabel(kb: number): string {
  return kb >= 1024 ? `${kb / 1024} MB` : `${kb} KB`;
}

/** Split the form's values into the order's person label and the spec options. */
export function splitValues(fields: FormField[], values: Record<string, string>) {
  const options: Record<string, unknown> = {};
  let person = "";
  for (const f of fields) {
    const v = values[f.name] ?? (f.default !== undefined ? String(f.default) : "");
    if (f.name === "person_label") person = v;
    else options[f.name] = v;
  }
  return { person, options };
}
