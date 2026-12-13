"use client";
/** New work order, usually opened from a stop, a fault or a machine page with the problem already filled in. */
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Button, Card, CardHeader, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { formatDowntime } from "./logic";
import { prefillFromQuery } from "./orders-logic";
import { useOrders, usePeople, usePlaces } from "./orders-store";
import { PRIORITIES, UNASSIGNED, type Priority } from "./orders-types";
import { PRIORITY_LABEL } from "./orders-logic";
import { ReadOnlyNote } from "./orders-view";

export function NewOrderView() {
  const q = useSearchParams();
  const router = useRouter();
  const places = usePlaces();
  const people = usePeople();
  const { create } = useOrders();
  const byId = new Map((places.data ?? []).map((p) => [p.machine_id, p]));
  const prefill = prefillFromQuery(new URLSearchParams(q.toString()), (id) => byId.get(id)?.machine ?? null);
  const [title, setTitle] = useState<string | null>(null);
  const [machine, setMachine] = useState<string | null>(null);
  const [priority, setPriority] = useState<Priority>(prefill.fault_code ? "high" : "normal");
  const [assignee, setAssignee] = useState(UNASSIGNED);
  const [due, setDue] = useState("");
  const [note, setNote] = useState("");
  if (!places.data && !places.error) return <Loading label="Loading machines…" />;

  const machineId = machine ?? prefill.machine_id ?? "";
  const place = byId.get(machineId);
  // A name that arrives after the places load must still be used in the title.
  const effectiveTitle = title ?? prefillFromQuery(new URLSearchParams(q.toString()), (id) => byId.get(id)?.machine ?? null).title;
  const valid = effectiveTitle.trim().length > 0;
  const src = prefill.source;
  const label = place && src.kind !== "manual" ? src.label.replace(/^Machine$/, place.machine) : src.label;

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <Breadcrumbs items={[{ label: "Work orders", href: "/work-orders" }, { label: "New" }]} />
      <PageHeader title="New work order" description={src.kind === "manual" ? "Describe the job and who should do it." : `From ${label}. Nothing here is sent to your CMMS.`} />
      <ReadOnlyNote />
      <form onSubmit={(e) => {
        e.preventDefault();
        if (!valid) return;
        const o = create({
          title: effectiveTitle, machine_id: machineId || null, machine_name: place?.machine ?? null, line_id: place?.line_id ?? null, line_name: place?.line ?? null,
          priority, assignee: people.find((p) => p.id === assignee) ?? null, due_on: due || null, note,
          prefill: { source: { ...src, label }, fault_code: prefill.fault_code, stop_minutes: prefill.stop_minutes, cause: prefill.cause, cause_source: prefill.cause_source },
        });
        router.push(`/work-orders/${encodeURIComponent(o.id)}`);
      }}>
        <Card>
          <CardHeader title="The job" />
          <div className="grid gap-4 px-4 py-4 sm:grid-cols-2">
            <div className="sm:col-span-2"><Field label="What needs doing?"><Input value={effectiveTitle} onChange={(e) => setTitle(e.target.value)} maxLength={200} required /></Field></div>
            <Field label="Machine">
              <Select value={machineId} onChange={(e) => setMachine(e.target.value)}>
                <option value="">Not tied to a machine</option>
                {(places.data ?? []).map((p) => <option key={p.machine_id} value={p.machine_id}>{p.machine} · {p.line}</option>)}
              </Select>
            </Field>
            <Field label="Priority">
              <Select value={priority} onChange={(e) => setPriority(e.target.value as Priority)}>
                {PRIORITIES.map((p) => <option key={p} value={p}>{PRIORITY_LABEL[p]}</option>)}
              </Select>
            </Field>
            <Field label="Assign to">
              <Select value={assignee} onChange={(e) => setAssignee(e.target.value)}>
                <option value={UNASSIGNED}>Unassigned</option>
                {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </Select>
            </Field>
            <Field label="Due date"><Input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
            <div className="sm:col-span-2"><Field label="Note (optional)"><Input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} /></Field></div>
          </div>
          {(prefill.fault_code || prefill.stop_minutes != null || prefill.cause) && (
            <dl className="grid gap-2 border-t border-line px-4 py-3 text-sm sm:grid-cols-3" aria-label="Carried from the problem">
              {prefill.fault_code && <div><dt className="text-xs text-ink-muted">Fault code</dt><dd className="font-mono">{prefill.fault_code}</dd></div>}
              {prefill.stop_minutes != null && <div><dt className="text-xs text-ink-muted">Stop length</dt><dd>{formatDowntime(prefill.stop_minutes)}</dd></div>}
              {prefill.cause && <div><dt className="text-xs text-ink-muted">Cause (cited)</dt><dd>{prefill.cause}{prefill.cause_source && <span className="text-ink-muted"> · {prefill.cause_source}</span>}</dd></div>}
            </dl>
          )}
          <div className="flex justify-end gap-2 border-t border-line px-4 py-3">
            <Link href="/work-orders" className="inline-flex h-10 items-center rounded-md px-3 text-sm text-ink-muted hover:text-ink md:h-9">Cancel</Link>
            <Button type="submit" variant="primary" disabled={!valid}>Create work order</Button>
          </div>
        </Card>
      </form>
    </div>
  );
}
