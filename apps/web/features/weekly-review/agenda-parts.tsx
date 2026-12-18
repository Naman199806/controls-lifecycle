"use client";
/** Small parts of the agenda shared by the page and meeting mode (brief 241): the facts of one item, last week's actions
 *  with their state, and the form that records a decision or an action. Nothing here decides: the rule that put an item
 *  on the agenda is shown with it. */
import Link from "next/link";
import { useState } from "react";
import { FormField, Form, SaveBar, useForm, type Schema } from "@/components/form";
import { Badge, Button, Input, Select } from "@/components/ui/primitives";
import { ME, usePeople } from "@/features/tickets/store";
import { closeCarried } from "./meeting-api";
import { captureError, defaultDue, factLine, needsReason, outcomeError, stateLabel } from "./meeting-logic";
import type { Capture, Carried, MeetingItem } from "./meeting-types";

const today = () => new Date().toISOString().slice(0, 10);
const STATE_TONE = { done: "success", late: "danger", open: "neutral", dropped: "neutral" } as const;

export function StateBadge({ state }: { state: string }) {
  return <Badge tone={STATE_TONE[state as keyof typeof STATE_TONE] ?? "neutral"}>{stateLabel(state)}</Badge>;
}

/** Where a fact leads: the ticket, the project or the line book change behind it. */
function factHref(kind: string, f: Record<string, unknown>): string | null {
  if (kind === "tickets" && f.id) return `/tickets/${encodeURIComponent(String(f.id))}`;
  if (kind === "projects" && f.id) return `/projects?open=${encodeURIComponent(String(f.id))}`;
  if (kind === "last_actions" && f.ticket_id) return `/tickets/${encodeURIComponent(String(f.ticket_id))}`;
  return null;
}

export function ItemFacts({ item, large }: { item: MeetingItem; large?: boolean }) {
  if (item.facts.length === 0) return item.kind === "custom" ? null : <p className="text-sm text-ink-muted">Nothing found.</p>;
  return (
    <ul className={`space-y-1.5 ${large ? "text-lg sm:text-2xl" : "text-sm"}`} aria-label={`${item.title}: what the rule found`}>
      {item.facts.map((f, i) => {
        const href = factHref(item.kind, f);
        const line = factLine(item.kind, f);
        return <li key={String(f.id ?? f.key ?? i)} data-fact={item.kind} className="rounded-md border border-line bg-surface px-3 py-2">{href ? <Link href={href} className="underline-offset-2 hover:underline">{line}</Link> : line}</li>;
      })}
    </ul>
  );
}

/** Last week's actions, each done, late or dropped. Late and dropped keep a written reason. */
export function CarriedList({ meetingId, carried, locked, large, onClosed }: {
  meetingId: string; carried: Carried[]; locked: boolean; large?: boolean; onClosed: () => void;
}) {
  const [open, setOpen] = useState<{ id: string; outcome: "late" | "dropped" } | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const close = async (id: string, outcome: "done" | "late" | "dropped", why: string) => {
    const bad = outcomeError(outcome, why);
    if (bad) { setError(bad); return; }
    setBusy(true); setError("");
    try { await closeCarried(meetingId, id, outcome, why.trim()); setOpen(null); setReason(""); onClosed(); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not save."); }
    finally { setBusy(false); }
  };
  if (carried.length === 0) return <p className="text-sm text-ink-muted">No actions carried over from last week.</p>;
  return (
    <ul className={`space-y-2 ${large ? "text-lg sm:text-xl" : "text-sm"}`} aria-label="Last week's actions">
      {carried.map((c) => {
        const closed = c.state === "done" || (c.reason !== "" && c.state === "late") || c.state === "dropped";
        return (
          <li key={c.id} data-carried={c.id} data-state={c.state} className="rounded-md border border-line bg-surface px-3 py-2">
            <div className="flex flex-wrap items-center gap-2">
              <StateBadge state={c.state} />
              <span className="font-medium">{c.text}</span>
              <span className="text-ink-muted">· {c.owner_name}{c.due_on ? ` · due ${c.due_on}` : ""}{c.ticket_number ? ` · ` : ""}
                {c.ticket_id && <Link href={`/tickets/${encodeURIComponent(c.ticket_id)}`} className="underline-offset-2 hover:underline">{c.ticket_number}</Link>}</span>
            </div>
            {c.reason && <p className="mt-1 text-ink-muted">Reason: {c.reason}</p>}
            {!locked && !closed && (
              <div className="mt-2 flex flex-wrap gap-2">
                <Button size="sm" disabled={busy} onClick={() => close(c.id, "done", "")} className="min-h-11 md:min-h-0">Mark done</Button>
                <Button size="sm" disabled={busy} onClick={() => { setOpen({ id: c.id, outcome: "late" }); setError(""); }} className="min-h-11 md:min-h-0">Still late</Button>
                <Button size="sm" disabled={busy} onClick={() => { setOpen({ id: c.id, outcome: "dropped" }); setError(""); }} className="min-h-11 md:min-h-0">Drop it</Button>
              </div>
            )}
            {open?.id === c.id && (
              <form className="mt-2 flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); void close(c.id, open.outcome, reason); }} aria-label="Why">
                <label className="min-w-0 flex-1 text-xs font-medium">Why is it {open.outcome === "late" ? "still late" : "dropped"}? ({needsReason(open.outcome) ? "required" : "optional"})
                  <Input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={400} className="mt-1 h-11" autoFocus />
                </label>
                <Button type="submit" variant="primary" disabled={busy} className="h-11">Save</Button>
                <Button type="button" onClick={() => setOpen(null)} className="h-11">Cancel</Button>
              </form>
            )}
          </li>
        );
      })}
      {error && <li role="alert" className="text-sm font-medium text-danger">{error}</li>}
    </ul>
  );
}

const SCHEMA: Schema<Record<"text" | "ownerId" | "due_on", string>> = { text: { label: "What was decided or has to happen", required: true }, ownerId: { label: "Owner" }, due_on: { label: "Due date" } };

/** A decision or an action in one step. An action needs an owner and becomes a ticket with a due date. */
export function CaptureForm({ itemId, onSave, large }: { itemId: string | null; onSave: (c: Capture) => Promise<void>; large?: boolean }) {
  const people = usePeople();
  const [kind, setKind] = useState<"decision" | "action">("action");
  const [serverError, setServerError] = useState("");
  const f = useForm("capture", SCHEMA, { text: "", ownerId: "", due_on: defaultDue(today()) });
  const submit = f.handleSubmit(async (v) => {
    const c: Capture = { kind, text: v.text, ownerId: v.ownerId, due_on: kind === "action" ? v.due_on : "", itemId };
    const bad = captureError(c, today());
    if (bad) { setServerError(bad); return; }
    setServerError("");
    try { await onSave(c); f.reset(); f.set("text", ""); f.set("ownerId", ""); }
    catch (e) { setServerError(e instanceof Error ? e.message : "Could not save."); }
  });
  const big = large ? "h-14 text-lg" : "h-11";
  return (
    <Form label="Record a decision or an action" onSubmit={submit} summary={f.summary} summaryRef={f.summaryRef}>
      <div role="radiogroup" aria-label="What are you recording" className="flex gap-2">
        {(["action", "decision"] as const).map((k) => (
          <Button key={k} type="button" role="radio" aria-checked={kind === k} variant={kind === k ? "primary" : "secondary"} onClick={() => setKind(k)} className={big}>{k === "action" ? "Action" : "Decision"}</Button>
        ))}
      </div>
      <FormField id={f.fieldId("text")} label={kind === "action" ? "What has to happen?" : "What was decided?"} required error={f.errorFor("text")}>
        <Input {...f.bind("text")} maxLength={400} className={big} />
      </FormField>
      {kind === "action" && (
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField id={f.fieldId("ownerId")} label="Owner" required hint="One person accountable.">
            <Select {...f.bind("ownerId")} className={big}>
              <option value="">Pick an owner…</option>
              {people.map((p) => <option key={p.id} value={p.id}>{p.name}{p.id === ME.id ? " (you)" : ""}</option>)}
            </Select>
          </FormField>
          <FormField id={f.fieldId("due_on")} label="Due"><Input type="date" {...f.bind("due_on")} className={big} /></FormField>
        </div>
      )}
      {serverError && <p role="alert" className="text-sm font-medium text-danger">{serverError}</p>}
      <SaveBar label={kind === "action" ? "Add action (makes a ticket)" : "Record decision"} />
    </Form>
  );
}
