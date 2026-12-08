"use client";
import { Badge, Field, Input, Select } from "@/components/ui/primitives";
import { materialsFor, rangeHint, unitLabel } from "./logic";
import type { Params, ParamSpec, Template } from "./types";

type Props = {
  template: Template;
  values: Params;
  errors: Record<string, string>;
  reasons: Record<string, string>;
  disabled?: boolean;
  onChange: (name: string, value: string) => void;
};

function Hint({ spec, reason, error }: { spec: ParamSpec; reason?: string; error?: string }) {
  return (
    <>
      {error ? <span className="text-danger">{error}</span> : rangeHint(spec)}
      {reason && (
        <span className="mt-1 flex items-start gap-1.5 text-ink-muted">
          <Badge tone="info">AI</Badge><span>{reason}</span>
        </span>
      )}
    </>
  );
}

/** One input per template parameter: units on every number, choices as selects, materials filtered by process. */
export function ParamForm({ template, values, errors, reasons, disabled, onChange }: Props) {
  const process = values.process;
  return (
    <div className="grid grid-cols-1 gap-x-4 gap-y-3 sm:grid-cols-2">
      {template.params.map((p) => {
        const id = `param-${p.name}`;
        const unit = unitLabel(p.unit);
        const label = <>{p.label}{unit && p.kind !== "choice" && <span className="font-normal text-ink-muted"> ({unit})</span>}</>;
        const err = errors[p.name];
        if (p.kind === "choice") {
          const options = p.name === "process" ? template.processes.map((o) => ({ value: o.key, label: o.label }))
            : p.name === "material" ? materialsFor(template, process).map((o) => ({ value: o.key, label: o.label }))
            : p.choices.map((c) => ({ value: c, label: p.unit === "deg" ? `${c}°` : c }));
          const current = String(values[p.name] ?? "");
          if (current && !options.some((o) => o.value === current)) {
            const m = template.materials.find((x) => x.key === current);
            options.push({ value: current, label: `${m?.label ?? current} (not for this process)` });
          }
          return (
            <Field key={p.name} label={label} hint={<Hint spec={p} reason={reasons[p.name]} error={err} />}>
              <Select id={id} value={current} disabled={disabled} aria-invalid={err ? true : undefined}
                onChange={(e) => onChange(p.name, e.target.value)}>
                {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </Select>
            </Field>
          );
        }
        return (
          <Field key={p.name} label={label} hint={<Hint spec={p} reason={reasons[p.name]} error={err} />}>
            <Input id={id} type="number" inputMode="decimal" value={String(values[p.name] ?? "")} disabled={disabled}
              min={p.min ?? undefined} max={p.max ?? undefined} step={p.step ?? (p.kind === "integer" ? 1 : "any")}
              aria-invalid={err ? true : undefined} className="tabular-nums"
              onChange={(e) => onChange(p.name, e.target.value)} />
          </Field>
        );
      })}
    </div>
  );
}
