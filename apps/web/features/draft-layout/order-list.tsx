"use client";
/** The machines in the order product flows: drag a row, or use its arrows, and say where it stands. */
import { useState } from "react";
import { Button, cx, Select } from "@/components/ui/primitives";
import { describeRow, moveRow, PLACE_LABELS, setPlace, sizeText, type DraftMachine, type Entry, type Place } from "./logic";

export function OrderList({ order, machines, onChange }: { order: Entry[]; machines: DraftMachine[]; onChange: (order: Entry[]) => void }) {
  const [dragged, setDragged] = useState<number | null>(null);
  const byId = new Map(machines.map((m) => [m.machine_id, m]));
  const name = (id: string) => byId.get(id)?.name ?? "a removed machine";
  return (
    <ol aria-label="Machines in the order product flows" className="divide-y divide-line">
      {order.map((e, i) => {
        const machine = byId.get(e.machine_id);
        return (
          <li key={e.machine_id} data-machine={name(e.machine_id)} draggable
            onDragStart={(ev) => { ev.dataTransfer.setData("text/plain", e.machine_id); setDragged(i); }}
            onDragOver={(ev) => ev.preventDefault()}
            onDrop={(ev) => { ev.preventDefault(); if (dragged !== null) onChange(moveRow(order, dragged, i)); setDragged(null); }}
            onDragEnd={() => setDragged(null)}
            className={cx("flex cursor-grab flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2", dragged === i && "bg-surface-sunken", e.place !== "next" && "pl-10")}>
            <span className="w-7 text-right text-xs tabular-nums text-ink-muted">{i + 1}</span>
            <div className="min-w-48 flex-1">
              <div className="text-sm font-medium text-ink">{name(e.machine_id)}</div>
              <div className="text-xs text-ink-muted">{describeRow(order, i, name)}</div>
              {machine && <div className="text-xs text-ink-muted">{sizeText(machine)}. {machine.source}.</div>}
            </div>
            <div className="w-40">
              <Select aria-label={`Where ${name(e.machine_id)} stands`} value={e.place} disabled={i === 0}
                onChange={(ev) => onChange(setPlace(order, i, ev.target.value as Place))}>
                {(Object.keys(PLACE_LABELS) as Place[]).map((p) => <option key={p} value={p}>{PLACE_LABELS[p]}</option>)}
              </Select>
            </div>
            <Button size="sm" className="min-h-11 min-w-11 md:min-h-0 md:min-w-0" aria-label={`Move ${name(e.machine_id)} up`} disabled={i === 0} onClick={() => onChange(moveRow(order, i, i - 1))}>↑</Button>
            <Button size="sm" className="min-h-11 min-w-11 md:min-h-0 md:min-w-0" aria-label={`Move ${name(e.machine_id)} down`} disabled={i === order.length - 1} onClick={() => onChange(moveRow(order, i, i + 1))}>↓</Button>
          </li>
        );
      })}
    </ol>
  );
}
