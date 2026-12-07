"use client";
import { Field, Select } from "@/components/ui/primitives";
import { FIELD_LABELS } from "./logic";

/** Field -> header picker for generic CSVs (and to override a detected format's choice). */
export function MappingEditor({ fields, required, headers, value, onChange, disabled }: {
  fields: string[];
  required: string[];
  headers: string[];
  value: Record<string, string>;
  onChange: (next: Record<string, string>) => void;
  disabled?: boolean;
}) {
  return (
    <fieldset className="space-y-3" disabled={disabled}>
      <legend className="text-sm font-semibold text-ink">Column mapping</legend>
      <p className="text-xs text-ink-muted">
        Tell Racklore which column holds each value. Work order ID and Opened are required, plus an asset or a part column.
      </p>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {fields.map((f) => (
          <Field key={f} label={<>{FIELD_LABELS[f] ?? f}{required.includes(f) && <span className="text-danger"> *</span>}</>}>
            <Select value={value[f] ?? ""} onChange={(e) => onChange({ ...value, [f]: e.target.value })} aria-label={`Column for ${FIELD_LABELS[f] ?? f}`}>
              <option value="">Not in this file</option>
              {headers.filter(Boolean).map((h) => <option key={h} value={h}>{h}</option>)}
            </Select>
          </Field>
        ))}
      </div>
    </fieldset>
  );
}
