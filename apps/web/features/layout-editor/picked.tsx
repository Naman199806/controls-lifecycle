"use client";
/**
 * The bar at whatever is picked, with only what can be done to it (brief 349): Turn, Size, Which machine, Connect,
 * Numbers, Remove. A picked belt also shows its flow settings.
 */
import { useState } from "react";
import { Button, Card } from "@/components/ui/primitives";
import { beltLinks, itemSize, removeItem, removeLink, resizeItem, rotateItem, type MachineRef } from "./logic";
import { itemName, LengthField, LinkSettings, MachineSelect, TAP, type EditProps } from "./panel";
import type { Item, Link } from "./types";
import type { Unit } from "./units";

interface Props extends EditProps {
  item?: Item;
  link?: Link;
  machines: MachineRef[];
  unit: Unit;
  onConnect: (id: string) => void;
  onNumbers: () => void;
  onRemoved: () => void;
}

export function PickedBar({ drawing, apply, item, link, machines, unit, onConnect, onNumbers, onRemoved }: Props) {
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
        {item && (item.kind === "machine" || item.kind === "zone") && (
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
