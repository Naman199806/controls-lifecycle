"use client";
/**
 * The bar at whatever is picked, with only what can be done to it (briefs 349 and 350). One item: turn, size, which
 * machine, belt to, numbers, copy, lock, remove. Several: turn, line up, space evenly, copy, lock, remove. A picked belt
 * (brief 351) is reversed or straightened instead of turned and sized, and shows its settings. `docked` puts the buttons in one row that scrolls sideways, for a narrow screen.
 */
import { useState } from "react";
import { Button, Card, Field, Select } from "@/components/ui/primitives";
import { alignItems, setLocked, spaceEvenly, type Align } from "./arrange";
import { beltOf, reverseBelt, setBelt } from "./belts";
import { beltLinks, itemSize, resizeItem, updateItem, type MachineRef } from "./logic";
import { itemName, LengthField, LinkSettings, MachineSelect, TAP, type EditProps } from "./panel";
import { confirmSize, SOURCE_LABEL, type MachineSize } from "./sizes";
import type { Item, Link } from "./types";
import { formatLength, type Unit } from "./units";

interface Props extends EditProps {
  /** Everything picked; none when a link is. */
  items: Item[];
  link?: Link;
  machines: MachineRef[];
  unit: Unit;
  docked: boolean;
  onTurn: () => void;
  onCopy: () => void;
  onDuplicate: () => void;
  onRemove: () => void;
  /** A belt from the picked machine to this one, for those who do not drag. */
  onBelt: (to: string) => void;
  onNumbers: () => void;
  /** What is known about the picked machine's size; its data sheet's service clearance is offered. */
  known?: MachineSize;
}

const LINE_UP: [Align, string][] = [["left", "Left"], ["centre", "Centre"], ["right", "Right"], ["top", "Top"], ["middle", "Middle"], ["bottom", "Bottom"]];

export function PickedBar({ drawing, apply, items, link, machines, unit, docked, onTurn, onCopy, onDuplicate, onRemove, onBelt, onNumbers, known }: Props) {
  const [open, setOpen] = useState<"size" | "which" | "line" | "to" | null>(null);
  const toggle = (k: "size" | "which" | "line" | "to") => setOpen((o) => (o === k ? null : k));
  const item = items.length === 1 ? items[0] : undefined;
  const many = items.length > 1;
  const ids = items.map((i) => i.id);
  const free = items.filter((i) => !i.locked);
  const belts = item ? beltLinks(drawing, item.id) : link ? [link] : [];
  const name = item ? itemName(item) : many ? `${items.length} items` : "belt";
  const size = item ? itemSize(item) : null;
  const carried = item ? beltOf(drawing, item.id) : undefined;
  const belt = carried ?? link;
  const copyable = !carried && items.some((i) => i.kind !== "machine");
  const others = item?.kind === "machine" ? drawing.items.filter((i) => i.kind === "machine" && i.id !== item.id) : [];
  const row = docked ? "flex-nowrap overflow-x-auto [&>*]:shrink-0" : "flex-wrap";
  const act = (label: string, onClick: () => void, expanded?: boolean) => (
    <Button variant="ghost" className={TAP} aria-expanded={expanded} onClick={onClick}>{label}</Button>
  );
  return (
    <Card className="shadow-pop">
      <div role="toolbar" aria-label={`Picked: ${name}`} data-picked className={`flex items-center gap-1 p-1 ${row}`}>
        {free.length > 0 && !carried && act("Turn", onTurn)}
        {item && !item.locked && !carried && act("Size", () => toggle("size"), open === "size")}
        {belt && !items.some((i) => i.locked) && act("Reverse", () => apply((d) => reverseBelt(d, belt.id)))}
        {belt?.belt?.corners.length ? act("Straighten", () => apply((d) => setBelt(d, belt.id, { corners: [] }))) : null}
        {item?.size_source === "guess" && item.kind === "machine" && !item.locked && (
          <Button variant="ghost" className={TAP} title={item.size_note} onClick={() => apply((d) => confirmSize(d, item.id))}>Size is right</Button>
        )}
        {item && !item.part && (item.kind === "machine" || item.kind === "zone") && act("Which machine", () => toggle("which"), open === "which")}
        {others.length > 0 && act("Belt to", () => toggle("to"), open === "to")}
        {item && !item.locked && !carried && act("Numbers", onNumbers)}
        {many && free.length > 1 && act("Line up", () => toggle("line"), open === "line")}
        {many && free.length > 2 && act("Space evenly", () => apply((d) => spaceEvenly(d, ids)))}
        {copyable && act("Duplicate", onDuplicate)}
        {copyable && act("Copy", onCopy)}
        {free.length > 0 && !carried && act("Lock", () => apply((d) => setLocked(d, ids, true)))}
        {items.length > free.length && act("Unlock", () => apply((d) => setLocked(d, ids, false)))}
        {(free.length > 0 || link) && act("Remove", onRemove)}
      </div>
      {many && open === "line" && (
        <div role="group" aria-label="Line up" data-picked className={`flex gap-1 border-t border-line p-1 ${row}`}>
          {LINE_UP.map(([how, label]) => (
            <Button key={how} variant="ghost" className={TAP} onClick={() => apply((d) => alignItems(d, ids, how))}>{label}</Button>
          ))}
        </div>
      )}
      {item && !item.locked && open === "size" && size && (
        <div className="grid grid-cols-2 gap-2 border-t border-line p-2">
          <LengthField label="Width" unit={unit} mm={size.w} onCommit={(v) => apply((d) => resizeItem(d, item.id, v, itemSize(item).d))} />
          <LengthField label="Depth" unit={unit} mm={size.d} onCommit={(v) => apply((d) => resizeItem(d, item.id, itemSize(item).w, v))} />
          {item.kind === "machine" && (
            <>
              <p className="col-span-2 text-xs text-ink-muted">
                Size: {item.size_source ? SOURCE_LABEL[item.size_source] : "source not recorded"}{item.size_note ? `. ${item.size_note}` : ""}
              </p>
              <LengthField label="Clear space for service" unit={unit} mm={item.clear_mm ?? 0} min={0}
                onCommit={(v) => apply((d) => updateItem(d, item.id, { clear_mm: Math.min(Math.round(v), 20_000) }))} />
              <div className="self-end">
                {known?.clear_mm && known.clear_mm !== item.clear_mm ? (
                  <Button className={TAP} onClick={() => apply((d) => updateItem(d, item.id, { clear_mm: known.clear_mm! }))}>
                    Data sheet: {formatLength(known.clear_mm, unit)}
                  </Button>
                ) : <p className="pb-3 text-xs text-ink-muted">{item.clear_mm ? "0 turns it off." : "Off."}</p>}
              </div>
            </>
          )}
        </div>
      )}
      {item && open === "to" && (
        <div className="border-t border-line p-2">
          <Field label="The product goes next to">
            <Select className={TAP} value="" onChange={(e) => { if (e.target.value) onBelt(e.target.value); }}>
              <option value="">Choose a machine</option>
              {others.map((m) => <option key={m.id} value={m.id}>{itemName(m)}</option>)}
            </Select>
          </Field>
        </div>
      )}
      {item && open === "which" && (
        <div className="border-t border-line p-2"><MachineSelect label="Which machine is this?" item={item} machines={machines} apply={apply} /></div>
      )}
      {belts.length > 0 && !open && (
        <div className="space-y-3 border-t border-line p-2">
          {belts.map((l) => <LinkSettings key={l.id} drawing={drawing} link={l} apply={apply} unit={unit} />)}
        </div>
      )}
    </Card>
  );
}
