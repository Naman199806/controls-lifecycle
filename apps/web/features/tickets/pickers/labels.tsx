"use client";
import { cx } from "@/components/ui/primitives";
import { Combobox, type Option } from "@/components/ui/combobox";
import { useCanCreateLabel } from "./data";
import { labelTone, suggestLabels } from "./rank";
import { REMOVE, type PickerProps } from "./shared";

export function LabelsPicker({ t, all, run, canEdit }: PickerProps) {
  const mayCreate = useCanCreateLabel();
  const options = (query: string): Option[] => {
    const { items, create } = suggestLabels(all, t, t.labels, query);
    const out: Option[] = items.map((l) => ({ id: l.name, label: l.name, dot: labelTone(l.name), hint: `${l.count} ${l.count === 1 ? "ticket" : "tickets"}` }));
    if (create) out.push(mayCreate ? { id: `+${create}`, label: `Create label '${create}'` } : { id: "+no", label: "Your role cannot create labels", disabled: true });
    return out;
  };
  return (
    <>
      <ul className="flex flex-wrap gap-1.5" aria-label="Labels">
        {t.labels.map((l) => (
          <li key={l} className="inline-flex items-center gap-1 rounded-full border border-line px-2 py-0.5 text-xs">
            <span aria-hidden className={cx("size-2 rounded-full", labelTone(l))} />{l}
            {canEdit && <button type="button" aria-label={`Remove label ${l}`} className={REMOVE} onClick={() => run({ kind: "labels", to: t.labels.filter((x) => x !== l) })}>×</button>}
          </li>
        ))}
        {t.labels.length === 0 && <li className="text-xs text-ink-muted">None</li>}
      </ul>
      {canEdit && <Combobox label="Add a label" placeholder="Add a label" options={options} empty="No more labels."
        onPick={(o) => run({ kind: "labels", to: [...t.labels, o.id.replace(/^\+/, "")] })} />}
    </>
  );
}
