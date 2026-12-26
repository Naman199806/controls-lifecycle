"use client";
/**
 * The panels: the full numbers of one item (millimetres, also the exact way to move and size it), a belt's flow settings,
 * and behind "More": versions, floor size, snap and the person's length unit.
 */
import { useId, useState } from "react";
import { Button, Card, Field, Input, Select } from "@/components/ui/primitives";
import { beltLength, PER_METRE, setBelt, suggestBuffer } from "./belts";
import { bounds, itemSize, placeRect, removeLink, resizeItem, rotateItem, setMachine, updateItem, updateLink, type MachineRef } from "./logic";
import type { Drawing, Item, Link, LinkKind, Point, Version } from "./types";
import { formatLength, grids, parseLength, type Unit } from "./units";
import { setUnit } from "./use-unit";

export const TAP = "min-h-11";

export interface EditProps { drawing: Drawing; apply: (fn: (d: Drawing) => Drawing) => void }

export const itemName = (i: Item) => i.label || `${i.kind} ${i.id.slice(0, 4)}`;

/** A number committed on Enter or on leaving the box, so typing "1200" is one undo step, not four. */
function NumberField({ label, value, onCommit, min = 0 }: { label: string; value: number; onCommit: (v: number) => void; min?: number }) {
  const commit = (el: HTMLInputElement) => {
    const v = Number(el.value);
    if (el.value.trim() === "" || !Number.isFinite(v) || v < min) el.value = String(value);
    else if (v !== value) onCommit(v);
  };
  return (
    <Field label={label}>
      <Input key={value} className={TAP} type="number" inputMode="numeric" defaultValue={value} min={min}
        onBlur={(e) => commit(e.currentTarget)} onKeyDown={(e) => { if (e.key === "Enter") commit(e.currentTarget); }} />
    </Field>
  );
}

/** A length in the person's unit ("2.4 m", "7' 10"). Committed only when the text was changed, so rounding never moves anything. */
export function LengthField({ label, mm, unit, onCommit, min = 100 }: { label: string; mm: number; unit: Unit; onCommit: (mm: number) => void; min?: number }) {
  const shown = formatLength(mm, unit), help = useId();
  const [wrong, setWrong] = useState(false);
  const commit = (el: HTMLInputElement) => {
    if (el.value === shown) return setWrong(false);
    const v = parseLength(el.value, unit);
    setWrong(v === null || v < min);
    if (v === null || v < min) el.value = shown;
    else onCommit(v);
  };
  return (
    <div>
      <Field label={label}>
        <Input key={shown} className={TAP} defaultValue={shown} aria-describedby={wrong ? help : undefined}
          onBlur={(e) => commit(e.currentTarget)} onKeyDown={(e) => { if (e.key === "Enter") commit(e.currentTarget); }} />
      </Field>
      {wrong && <p id={help} role="alert" className="mt-1 text-xs text-danger">Type a length of at least {formatLength(min, unit)}, like {unit === "m" ? "2.4 m" : "7' 10\""}.</p>}
    </div>
  );
}

export function MachineSelect({ label, item, machines, apply }: { label: string; item: Item; machines: MachineRef[]; apply: EditProps["apply"] }) {
  return (
    <Field label={label}>
      <Select className={TAP} value={item.machine_id ?? ""} onChange={(e) => apply((d) => setMachine(d, item.id, machines.find((m) => m.id === e.target.value) ?? null))}>
        <option value="">Not a machine</option>
        {machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
      </Select>
    </Field>
  );
}

export function NumbersPanel({ item, machines, apply }: { item: Item; machines: MachineRef[]; apply: EditProps["apply"] }) {
  const b = bounds(item.footprint), size = itemSize(item), id = item.id;
  return (
    <fieldset className="grid grid-cols-2 gap-2" disabled={item.locked}>
      {item.locked && <p className="col-span-2 text-xs text-ink-muted">Locked. Unlock it to change it.</p>}
      <div className="col-span-2"><MachineSelect label="Machine" item={item} machines={machines} apply={apply} /></div>
      <div className="col-span-2">
        <Field label="Name">
          <Input key={item.label} className={TAP} defaultValue={item.label} maxLength={120}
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
    </fieldset>
  );
}

/** Length of a belt and the buffer it suggests until a person accepts it; width, height and density when asked (brief
 *  351). Short, so that the bar does not cover the belt. */
function BeltSettings({ drawing, link, apply, unit, title }: EditProps & { link: Link; unit: Unit; title: string }) {
  const [perMetre, setPerMetre] = useState(PER_METRE);
  const [sizing, setSizing] = useState(false);
  const item = drawing.items.find((i) => i.id === link.belt?.item_id);
  if (!link.belt || !item) return null;
  const length = beltLength(link.path as Point[]), idea = suggestBuffer(length, perMetre);
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-sm text-ink">Length {formatLength(length, unit)}</p>
        <Button variant="ghost" className={TAP} aria-expanded={sizing} onClick={() => setSizing(!sizing)}>Belt size</Button>
      </div>
      {link.buffer_units !== idea && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-dashed border-line-strong px-2 py-1" data-testid="buffer-suggestion">
          <p className="text-sm text-ink">Suggestion, not saved: {idea} units</p>
          <Button className={TAP} aria-label={`Use ${idea} as the buffer, ${title}`} onClick={() => apply((d) => updateLink(d, link.id, { buffer_units: idea }))}>Use {idea}</Button>
        </div>
      )}
      {sizing && (
        <div className="grid grid-cols-3 gap-2">
          <LengthField label="Belt width" unit={unit} mm={link.belt.width_mm} onCommit={(v) => apply((d) => setBelt(d, link.id, { width_mm: Math.min(Math.round(v), 5000) }))} />
          <LengthField label="Belt height" unit={unit} mm={item.height_mm} min={0} onCommit={(v) => apply((d) => updateItem(d, item.id, { height_mm: Math.min(Math.round(v), 100_000) }))} />
          <Field label="Units per metre">
            <Input className={TAP} type="number" min={0} step="0.5" value={perMetre}
              onChange={(e) => setPerMetre(Math.max(0, Math.min(1000, Number(e.target.value) || 0)))} />
          </Field>
        </div>
      )}
    </>
  );
}

/** One belt's settings: what runs on it, how big it is and how much it holds. */
export function LinkSettings({ drawing, link, apply, unit }: EditProps & { link: Link; unit: Unit }) {
  const name = (id: string) => { const i = drawing.items.find((x) => x.id === id); return i ? itemName(i) : "?"; };
  const title = `${name(link.from_item)} to ${name(link.to_item)}`;
  return (
    <div className="space-y-2" role="group" aria-label={`Belt ${title}`}>
      <p className="text-sm font-medium text-ink">{title}</p>
      <div className="flex flex-wrap items-center gap-2">
        <div className="w-32">
          <Select className={TAP} aria-label={`Link kind, ${title}`} value={link.kind} onChange={(e) => apply((d) => updateLink(d, link.id, { kind: e.target.value as LinkKind }))}>
            <option value="product">Product</option>
            <option value="scrap">Scrap</option>
            <option value="utility">Utility</option>
          </Select>
        </div>
        <Input className={`max-w-24 ${TAP}`} key={link.buffer_units ?? "none"} aria-label={`Buffer in units, ${title}`} type="number" min={0} placeholder="Buffer" defaultValue={link.buffer_units ?? ""}
          onBlur={(e) => {
            const v = e.currentTarget.value === "" ? null : Math.max(0, Math.min(1_000_000, Math.round(Number(e.currentTarget.value))));
            if (v !== link.buffer_units) apply((d) => updateLink(d, link.id, { buffer_units: v }));
          }}
          onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
        <Button variant="ghost" className={TAP} aria-label={`Remove link ${title}`} onClick={() => apply((d) => removeLink(d, link.id))}>Remove link</Button>
      </div>
      <BeltSettings drawing={drawing} link={link} apply={apply} unit={unit} title={title} />
    </div>
  );
}

const SNAP_OFF = "Snap off";

export function FloorSettings({ drawing, apply, unit, snapStep, onSnapStep }: EditProps & { unit: Unit; snapStep: number; onSnapStep: (n: number) => void }) {
  const steps = grids(unit);
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2">
        <LengthField label="Floor width" unit={unit} mm={drawing.width_mm} min={1000} onCommit={(v) => apply((d) => ({ ...d, width_mm: Math.min(v, 10_000_000) }))} />
        <LengthField label="Floor depth" unit={unit} mm={drawing.depth_mm} min={1000} onCommit={(v) => apply((d) => ({ ...d, depth_mm: Math.min(v, 10_000_000) }))} />
      </div>
      <Field label="Snap to grid">
        <Select className={TAP} value={steps[snapStep]} onChange={(e) => onSnapStep(steps.indexOf(Number(e.target.value)))}>
          {steps.map((g) => <option key={g} value={g}>{g ? formatLength(g, unit) : SNAP_OFF}</option>)}
        </Select>
      </Field>
      <Field label="Lengths in">
        <Select className={TAP} value={unit} onChange={(e) => setUnit(e.target.value as Unit)}>
          <option value="m">Metres</option>
          <option value="ft">Feet and inches</option>
        </Select>
      </Field>
    </div>
  );
}

const day = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function VersionList({ versions, open, onRestore, busy, editable }:
  { versions: Version[]; open: number | null; onRestore: (v: number) => void; busy: boolean; editable: boolean }) {
  return (
    <section aria-label="Versions">
      <h3 className="text-sm font-semibold text-ink">Versions</h3>
      <p className="text-xs text-ink-muted">Restoring copies an old version into a new draft</p>
      {!versions.length ? <p className="py-2 text-sm text-ink-muted">Nothing saved yet.</p> : (
        <ul className="divide-y divide-line">
          {versions.slice(0, 8).map((v) => (
            <li key={v.version} className="flex items-center justify-between gap-2 py-2 text-sm">
              <span className="min-w-0">
                <span className="block font-medium text-ink">
                  Version {v.version}{v.current ? ", current" : v.status === "draft" ? ", draft" : ""}{v.version === open ? " (open)" : ""}
                </span>
                <span className="block text-xs text-ink-muted">{day(v.created_at)}</span>
              </span>
              {editable && v.version !== open && (
                <Button className={TAP} disabled={busy} aria-label={`Restore version ${v.version}`} onClick={() => onRestore(v.version)}>Restore</Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The panel beside the drawing (over its foot on a tablet). Not modal: the drawing stays usable. */
export function SidePanel({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  return (
    <Card aria-label={title} className="fixed inset-x-0 bottom-0 z-40 max-h-96 overflow-y-auto lg:static lg:max-h-none lg:w-72 lg:shrink-0 lg:self-start">
      <div className="flex items-center justify-between gap-2 border-b border-line px-3 py-1">
        <h2 className="min-w-0 truncate text-sm font-semibold text-ink">{title}</h2>
        <Button variant="ghost" className={TAP} aria-label={`Close ${title}`} onClick={onClose}>Close</Button>
      </div>
      <div className="space-y-4 p-3">{children}</div>
    </Card>
  );
}
