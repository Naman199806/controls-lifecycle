"use client";
/**
 * "Act on this" (brief 185): from the biggest loss to a work order in one short form. The likely cause is quoted from
 * a past fix with its source; nothing is guessed. The order is made with brief 179's create flow and linked to the fault.
 */
import Link from "next/link";
import { useState } from "react";
import { Button, Field, Input, Select } from "@/components/ui/primitives";
import { listIncidents } from "@/features/incidents/api";
import { useLoad } from "@/features/plants/use-load";
import { useOrders, usePeople } from "@/features/work-orders/orders-store";
import { UNASSIGNED, type Order } from "@/features/work-orders/orders-types";
import { pastFix } from "./likely-cause";

export interface LossToAct { fault: string; machineId: string | null; machine: string; minutes: number; stops: number }

export function ActOnThis({ loss, lineId, lineName }: { loss: LossToAct; lineId: string; lineName: string }) {
  const [open, setOpen] = useState(false);
  const [made, setMade] = useState<Order | null>(null);
  const { create } = useOrders();
  const people = usePeople();
  const [what, setWhat] = useState("");
  const [owner, setOwner] = useState(UNASSIGNED);
  const [due, setDue] = useState("");
  const past = useLoad(async () => (open ? pastFix((await listIncidents({ machineId: loss.machineId ?? undefined }).catch(() => ({ items: [] }))).items, loss.fault, loss.machineId) : null),
    [open, loss.fault, loss.machineId]);

  if (made) {
    return <p role="status" className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm">
      Work order <Link className="font-medium text-accent-strong underline" href={`/work-orders/${encodeURIComponent(made.id)}`}>{made.number}</Link> made.
      When it is marked done, Racklore counts this fault for 14 days before and after.</p>;
  }
  if (!open) return <Button className="min-h-11 md:min-h-0" variant="primary" onClick={() => setOpen(true)} aria-expanded={false}>Act on this</Button>;
  const valid = what.trim().length > 0;
  return (
    <form aria-label="Act on this loss" className="space-y-3 rounded-md border border-line bg-surface-sunken p-3"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!valid) return;
        const place = { machine_id: loss.machineId, machine_name: loss.machine, line_id: lineId, line_name: lineName };
        setMade(await create({
          title: what.trim(), ...place, priority: "high", assignee: people.find((p) => p.id === owner) ?? null, due_on: due || null,
          prefill: { source: { kind: "fault", id: loss.fault, label: `Biggest loss: ${loss.fault} on ${loss.machine}`, href: `/lines/${encodeURIComponent(lineId)}` },
            fault_code: loss.fault, stop_minutes: Math.round(loss.minutes), cause: past.data?.text ?? null, cause_source: past.data?.source ?? null },
        }));
      }}>
      <p className="text-sm font-medium text-ink">{loss.fault} on {loss.machine}: {loss.stops} stops</p>
      <div aria-label="Likely cause" className="text-sm">
        <span className="text-xs font-medium text-ink-muted">Likely cause, from past fixes</span>
        {past.data
          ? <p className="text-ink">&ldquo;{past.data.text}&rdquo; <Link className="text-accent-strong underline" href={past.data.href}>{past.data.source}</Link></p>
          : <p className="text-ink-muted">{past.data === null && open ? "No past fix is written down for this fault on this machine." : ""}</p>}
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="sm:col-span-2"><Field label="What will be done?"><Input value={what} onChange={(e) => setWhat(e.target.value)} maxLength={200} required /></Field></div>
        <Field label="Owner"><Select value={owner} onChange={(e) => setOwner(e.target.value)}>
          <option value={UNASSIGNED}>Unassigned</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
        <Field label="Due date"><Input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
      </div>
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={!valid}>Make the work order</Button>
        <Button onClick={() => setOpen(false)}>Cancel</Button>
      </div>
    </form>
  );
}
