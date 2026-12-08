"use client";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, Select, cx } from "@/components/ui/primitives";
import { actionWorkOrder, addAction, updateAction } from "./api";
import type { ActionItem, ActionKind } from "./types";

export const ACTION_KINDS: Array<{ value: ActionKind; label: string; hint: string }> = [
  { value: "containment", label: "Containment", hint: "Keeps bad parts or a repeat stop out until it is fixed" },
  { value: "corrective", label: "Corrective", hint: "Fixes the cause" },
  { value: "preventive", label: "Preventive", hint: "Stops it coming back (PM, design, training)" },
];

/** Containment, corrective and preventive items: owner (you), due date, status; one can become a work order. */
export function ActionsPanel({ incidentId, actions, labels, readOnly, draft, onChanged }: {
  incidentId: string;
  actions: ActionItem[];
  labels: Map<string, string>;
  readOnly: boolean;
  draft?: { title: string; source_event_id: string } | null;
  onChanged: () => void;
}) {
  const [kind, setKind] = useState<ActionKind>("containment");
  // "Make action item" from an event remounts this panel (key = the event), so the draft is the start state.
  const [title, setTitle] = useState(draft?.title ?? "");
  const [due, setDue] = useState("");
  const [source, setSource] = useState<string | null>(draft?.source_event_id ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function run(fn: () => Promise<unknown>) {
    setBusy(true); setError(null);
    try { await fn(); onChanged(); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  const add = () => run(async () => {
    if (!title.trim()) throw new Error("Give the item a short title.");
    await addAction(incidentId, { kind, title: title.trim(), due_on: due || null, source_event_id: source });
    setTitle(""); setDue(""); setSource(null);
  });

  return (
    <Card aria-label="Action items">
      <CardHeader title="Action items" subtitle="Open items show on the dashboard and the machine page" />
      <div className="space-y-3 px-4 py-3">
        {error != null && <ErrorNotice error={error} />}
        {actions.length === 0 ? <p className="text-sm text-ink-muted">No action items yet.</p> : (
          <ul className="divide-y divide-line">
            {actions.map((a) => (
              <li key={a.id} className="py-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge tone={a.kind === "containment" ? "accent" : "neutral"}>{ACTION_KINDS.find((k) => k.value === a.kind)?.label}</Badge>
                  <Badge tone={a.status === "done" ? "success" : a.status === "cancelled" ? "neutral" : a.deferred_reason ? "info" : "danger"}>
                    {a.status === "open" && a.deferred_reason ? "Deferred" : a.status === "done" ? "Done" : a.status === "cancelled" ? "Cancelled" : "Open"}
                  </Badge>
                  {a.source_event_id && labels.get(a.source_event_id) && (
                    <a href={`#event-${a.source_event_id}`} className="font-mono text-[11px] text-ink-faint hover:text-ink">from {labels.get(a.source_event_id)}</a>
                  )}
                </div>
                <p className={cx("mt-1 text-sm text-ink", a.status !== "open" && "text-ink-muted")}>{a.title}</p>
                <p className="text-xs text-ink-faint">
                  {a.due_on ? `Due ${a.due_on}` : "No due date"}
                  {a.deferred_reason && ` · Deferred: ${a.deferred_reason}`}
                  {a.work_order_external_id && <> · Work order <span className="font-mono">{a.work_order_external_id}</span></>}
                </p>
                {!readOnly && (
                  <div className="mt-1 flex flex-wrap gap-2">
                    {a.status === "open" ? (
                      <>
                        <Button size="sm" onClick={() => run(() => updateAction(a.id, { status: "done" }))} disabled={busy}>Mark done</Button>
                        <Button size="sm" variant="ghost" onClick={() => run(() => updateAction(a.id, { status: "cancelled" }))} disabled={busy}>Cancel item</Button>
                        {!a.work_order_id && <Button size="sm" variant="ghost" onClick={() => run(() => actionWorkOrder(a.id))} disabled={busy}>Make work order</Button>}
                      </>
                    ) : <Button size="sm" variant="ghost" onClick={() => run(() => updateAction(a.id, { status: "open" }))} disabled={busy}>Reopen item</Button>}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        {!readOnly && (
          <form className="space-y-2 border-t border-line pt-3" onSubmit={(e) => { e.preventDefault(); void add(); }}>
            <p className="text-xs font-semibold text-ink">Add an item{source && labels.get(source) ? ` from ${labels.get(source)}` : ""}</p>
            <Field label="What"><Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="100% check of caps until the cam is in" maxLength={300} /></Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Kind">
                <Select value={kind} onChange={(e) => setKind(e.target.value as ActionKind)}>
                  {ACTION_KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
                </Select>
              </Field>
              <Field label="Due"><Input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
            </div>
            <Button type="submit" size="sm" variant="primary" disabled={busy}>Add item</Button>
          </form>
        )}
        <p className="text-xs text-ink-faint">A work order is created in this app only; nothing is sent to your CMMS.</p>
      </div>
    </Card>
  );
}
