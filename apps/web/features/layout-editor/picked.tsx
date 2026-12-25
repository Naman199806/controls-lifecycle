"use client";
/**
 * The bar at whatever is picked, with only what can be done to it (brief 349): Turn, Size, Which machine, Connect,
 * Numbers, Remove. A picked belt also shows its flow settings.
 */
import { useState } from "react";
import { Button, Card } from "@/components/ui/primitives";
import { beltLinks, itemSize, removeItem, removeLink, resizeItem, rotateItem, updateItem, type MachineRef } from "./logic";
import { itemName, LengthField, LinkSettings, MachineSelect, TAP, type EditProps } from "./panel";
import { confirmSize, SOURCE_LABEL, type MachineSize } from "./sizes";
import type { Item, Link } from "./types";
import { formatLength, type Unit } from "./units";

interface Props extends EditProps {
  item?: Item;
  link?: Link;
  machines: MachineRef[];
  unit: Unit;
  onConnect: (id: string) => void;
  onNumbers: () => void;
  onRemoved: () => void;
  /** What is known about the picked machine's size; its data sheet's service clearance is offered. */
  known?: MachineSize;
}

export function PickedBar({ drawing, apply, item, link, machines, unit, onConnect, onNumbers, onRemoved, known }: Props) {
  const [open, setOpen] = useState<"size" | "which" | null>(null);
  const toggle = (k: "size" | "which") => setOpen((o) => (o === k ? null : k));
  const belts = item ? beltLinks(drawing, item.id) : link ? [link] : [];
  const name = item ? itemName(item) : "belt";
  const size = item ? itemSize(item) : null;
  return (
    <Card className="shadow-pop">
      <div role="toolbar" aria-label={`Picked: ${name}`} data-picked className="flex flex-wrap items-center gap-1 p-1">
        {item && <Button variant="ghost" className={TAP} onClick={() => apply((d) => rotateItem(d, item.id, 90))}>Turn</Button>}
        {item && <Button variant="ghost" className={TAP} aria-expanded={open === "size"} onClick={() => toggle("size")}>Size</Button>}
        {item?.size_source === "guess" && item.kind === "machine" && (
          <Button variant="ghost" className={TAP} title={item.size_note} onClick={() => apply((d) => confirmSize(d, item.id))}>Size is right</Button>
        )}
        {item && !item.part && (item.kind === "machine" || item.kind === "zone") && (
          <Button variant="ghost" className={TAP} aria-expanded={open === "which"} onClick={() => toggle("which")}>Which machine</Button>
        )}
        {item && (item.kind === "machine" || item.kind === "conveyor") && (
          <Button variant="ghost" className={TAP} onClick={() => onConnect(item.id)}>Connect</Button>
        )}
        {item && <Button variant="ghost" className={TAP} onClick={onNumbers}>Numbers</Button>}
        <Button variant="ghost" className={TAP} onClick={() => {
          apply((d) => (item ? removeItem(d, item.id) : removeLink(d, link!.id)));
          onRemoved();
        }}>Remove</Button>
      </div>
      {item && open === "size" && size && (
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
      {item && open === "which" && (
        <div className="border-t border-line p-2"><MachineSelect label="Which machine is this?" item={item} machines={machines} apply={apply} /></div>
      )}
      {belts.length > 0 && !open && (
        <div className="space-y-3 border-t border-line p-2">
          {belts.map((l) => <LinkSettings key={l.id} drawing={drawing} link={l} apply={apply} />)}
        </div>
      )}
    </Card>
  );
}
