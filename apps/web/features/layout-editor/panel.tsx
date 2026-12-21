"use client";
/** The side panel: the selected item's numbers (also the keyboard way to move and size it), machines, links, versions. */
import { Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import {
  bounds, itemSize, placeRect, removeItem, removeLink, resizeItem, rotateItem, setMachine, updateItem, updateLink, type MachineRef,
} from "./logic";
import type { Drawing, Item, LinkKind, Version } from "./types";

/** A number committed on Enter or on leaving the box, so typing "1200" is one undo step, not four. */
function NumberField({ label, value, onCommit, min = 0 }: { label: string; value: number; onCommit: (v: number) => void; min?: number }) {
  const commit = (el: HTMLInputElement) => {
    const v = Number(el.value);
    if (el.value.trim() === "" || !Number.isFinite(v) || v < min) el.value = String(value);
    else if (v !== value) onCommit(v);
  };
  return (
    <Field label={label}>
      <Input key={value} type="number" inputMode="numeric" defaultValue={value} min={min}
        onBlur={(e) => commit(e.currentTarget)} onKeyDown={(e) => { if (e.key === "Enter") commit(e.currentTarget); }} />
    </Field>
  );
}

const itemName = (i: Item) => i.label || `${i.kind} ${i.id.slice(0, 4)}`;

interface EditProps { drawing: Drawing; apply: (fn: (d: Drawing) => Drawing) => void }

export function ItemPanel({ drawing, item, machines, apply }: EditProps & { item: Item; machines: MachineRef[] }) {
  const b = bounds(item.footprint), size = itemSize(item), id = item.id;
  return (
    <Card aria-label="Selected item">
      <CardHeader title={itemName(item)} subtitle={`${item.kind}, in millimetres`} />
      <div className="grid grid-cols-2 gap-2 p-3">
        <div className="col-span-2">
          <Field label="Machine">
            <Select value={item.machine_id ?? ""} onChange={(e) => apply((d) => setMachine(d, id, machines.find((m) => m.id === e.target.value) ?? null))}>
              <option value="">Not a machine</option>
              {machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </Select>
          </Field>
        </div>
        <div className="col-span-2">
          <Field label="Name">
            <Input key={item.label} defaultValue={item.label} maxLength={120}
              onBlur={(e) => { const v = e.currentTarget.value; if (v !== item.label) apply((d) => updateItem(d, id, { label: v })); }}
              onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
          </Field>
        </div>
        <NumberField label="From left" value={Math.round(b.x)} onCommit={(v) => apply((d) => placeRect(d, id, v, bounds(item.footprint).y))} />
        <NumberField label="From top" value={Math.round(b.y)} onCommit={(v) => apply((d) => placeRect(d, id, bounds(item.footprint).x, v))} />
        <NumberField label="Width" value={size.w} min={100} onCommit={(v) => apply((d) => resizeItem(d, id, v, itemSize(item).d))} />
        <NumberField label="Depth" value={size.d} min={100} onCommit={(v) => apply((d) => resizeItem(d, id, itemSize(item).w, v))} />
        <NumberField label="Rotation (degrees)" value={item.rotation_deg} onCommit={(v) => apply((d) => rotateItem(d, id, v - item.rotation_deg))} />
        <NumberField label="Height (for 3D)" value={item.height_mm} onCommit={(v) => apply((d) => updateItem(d, id, { height_mm: Math.min(v, 100_000) }))} />
        <div className="col-span-2 flex flex-wrap gap-2">
          <Button onClick={() => apply((d) => rotateItem(d, id, 90))}>Turn 90°</Button>
          <Button variant="danger" onClick={() => apply((d) => removeItem(d, id))}>Delete item</Button>
        </div>
      </div>
      <LinkList drawing={drawing} apply={apply} only={id} />
    </Card>
  );
}

export function LinkList({ drawing, apply, only }: EditProps & { only?: string }) {
  const name = new Map(drawing.items.map((i) => [i.id, itemName(i)]));
  const links = drawing.links.filter((l) => !only || l.from_item === only || l.to_item === only);
  if (!links.length) return null;
  return (
    <ul className="space-y-3 border-t border-line p-3" aria-label="Links">
      {links.map((l) => {
        const title = `${name.get(l.from_item)} to ${name.get(l.to_item)}`;
        return (
          <li key={l.id} className="space-y-1">
            <p className="text-sm font-medium text-ink">{title}</p>
            <div className="flex items-end gap-2">
              <Select aria-label={`Link kind, ${title}`} value={l.kind} onChange={(e) => apply((d) => updateLink(d, l.id, { kind: e.target.value as LinkKind }))}>
                <option value="product">Product</option>
                <option value="scrap">Scrap</option>
                <option value="utility">Utility</option>
              </Select>
              <Input className="max-w-20" key={l.buffer_units ?? "none"} aria-label={`Buffer in units, ${title}`} type="number" min={0} placeholder="Buffer" defaultValue={l.buffer_units ?? ""}
                onBlur={(e) => {
                  const v = e.currentTarget.value === "" ? null : Math.max(0, Math.min(1_000_000, Math.round(Number(e.currentTarget.value))));
                  if (v !== l.buffer_units) apply((d) => updateLink(d, l.id, { buffer_units: v }));
                }} />
              <Button variant="ghost" aria-label={`Remove link ${title}`} onClick={() => apply((d) => removeLink(d, l.id))}>Remove</Button>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export function DrawingPanel({ drawing, machines, apply, onPlace }: EditProps & { machines: MachineRef[]; onPlace: (m: MachineRef) => void }) {
  const missing = machines.filter((m) => !drawing.items.some((i) => i.machine_id === m.id));
  return (
    <Card aria-label="Drawing">
      <CardHeader title="Drawing" subtitle="The floor area, in millimetres" />
      <div className="grid grid-cols-2 gap-2 p-3">
        <NumberField label="Floor width" value={drawing.width_mm} min={1000} onCommit={(v) => apply((d) => ({ ...d, width_mm: Math.min(v, 10_000_000) }))} />
        <NumberField label="Floor depth" value={drawing.depth_mm} min={1000} onCommit={(v) => apply((d) => ({ ...d, depth_mm: Math.min(v, 10_000_000) }))} />
      </div>
      {missing.length > 0 && (
        <div className="border-t border-line p-3">
          <p className="mb-2 text-xs font-medium text-ink">Machines not on the drawing</p>
          <ul className="flex flex-wrap gap-2">
            {missing.map((m) => <li key={m.id}><Button size="sm" aria-label={`Place ${m.name}`} onClick={() => onPlace(m)}>{m.name}</Button></li>)}
          </ul>
        </div>
      )}
      <LinkList drawing={drawing} apply={apply} />
    </Card>
  );
}

const day = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function VersionPanel({ versions, open, onRestore, busy, editable }:
  { versions: Version[]; open: number | null; onRestore: (v: number) => void; busy: boolean; editable: boolean }) {
  return (
    <Card aria-label="Versions">
      <CardHeader title="Versions" subtitle="Restoring copies an old version into a new draft" />
      {!versions.length ? <p className="p-3 text-sm text-ink-muted">Nothing saved yet.</p> : (
        <ul className="divide-y divide-line">
          {versions.slice(0, 8).map((v) => (
            <li key={v.version} className="flex items-center justify-between gap-2 px-3 py-2 text-sm">
              <span className="min-w-0">
                <span className="block font-medium text-ink">
                  Version {v.version}{v.current ? ", current" : v.status === "draft" ? ", draft" : ""}{v.version === open ? " (open)" : ""}
                </span>
                <span className="block text-xs text-ink-muted">{day(v.created_at)}</span>
              </span>
              {editable && v.version !== open && (
                <Button size="sm" disabled={busy} aria-label={`Restore version ${v.version}`} onClick={() => onRestore(v.version)}>Restore</Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
