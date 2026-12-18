"use client";
/** The agenda of this week's meeting (brief 241): built from data by fixed rules, each item with the rule that put it there.
 *  The owner reorders, skips or adds items; everyone sees last week's actions first. Starts meeting mode. */
import { useState } from "react";
import { Form, FormField, SaveBar, useForm, type Schema } from "@/components/form";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Input } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useMe } from "@/features/tickets/store";
import { CarriedList, ItemFacts } from "./agenda-parts";
import { clock } from "./meeting-logic";
import type { Scope } from "./meeting-types";
import { MeetingMode } from "./meeting-mode";
import { SummaryView } from "./summary-view";
import type { Review } from "./types";
import { useMeeting, type MeetingApi } from "./use-meeting";

const NEW_ITEM: Schema<{ title: string }> = { title: { label: "The item", required: true } };

function AddItem({ onAdd }: { onAdd: (title: string) => Promise<void> }) {
  const f = useForm("agenda-add", NEW_ITEM, { title: "" });
  const [error, setError] = useState("");
  const submit = f.handleSubmit(async (v) => {
    try { await onAdd(v.title.trim()); f.set("title", ""); setError(""); } catch (e) { setError(e instanceof Error ? e.message : "Could not add it."); }
  });
  return (
    <Form label="Add an agenda item" onSubmit={submit} summary={f.summary} summaryRef={f.summaryRef} className="max-w-xl">
      <FormField id={f.fieldId("title")} label="Add an item" required error={f.errorFor("title")}><Input {...f.bind("title")} maxLength={200} className="h-11" placeholder="e.g. Safety walk results" /></FormField>
      {error && <p role="alert" className="text-sm font-medium text-danger">{error}</p>}
      <SaveBar label="Add to the agenda" />
    </Form>
  );
}

/** Focus goes back to the button that opened meeting mode, so the keyboard is not left on the page body. */
const focusStart = () => requestAnimationFrame(() => (document.querySelector('[data-testid="start-meeting"]') as HTMLElement | null)?.focus());

/** The agenda, then meeting mode over it. Used where nothing else needs to open the meeting (department and plant pages). */
export function MeetingHost({ scope, week, review, startOpen = false }: { scope: Scope; week: string | null; review?: Review; startOpen?: boolean }) {
  const me = useMe();
  const meet = useMeeting(scope, week, me.name);
  const [mode, setMode] = useState(startOpen);
  return (
    <>
      <MeetingPanel meet={meet} onStart={() => setMode(true)} />
      {mode && meet.meeting && <MeetingMode api={meet} review={review} onExit={() => { setMode(false); focusStart(); }} />}
    </>
  );
}

export function MeetingPanel({ meet, onStart }: { meet: MeetingApi; onStart: () => void }) {
  if (meet.error != null) return <ErrorNotice error={meet.error} />;
  const m = meet.meeting;
  if (!m) return <SkeletonRows rows={5} label="Building the agenda" />;
  const closed = m.status === "closed";
  const owner = m.is_owner && !closed;
  const ids = m.items.map((i) => i.id);
  return (
    <div className="space-y-4" data-testid="agenda">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-ink">Agenda for the week of {m.week_start}</h2>
          <p className="mt-1 flex flex-wrap gap-1.5 text-sm text-ink-muted">
            <Badge tone={closed ? "success" : m.status === "live" ? "accent" : "neutral"}>{closed ? "Closed" : m.status === "live" ? "In progress" : "Planned"}</Badge>
            <span>{m.items.filter((i) => !i.hidden).length} items · about {clock(m.planned_seconds)}{m.owner_name ? ` · owner ${m.owner_name}` : ""}</span>
          </p>
        </div>
        <Button variant="primary" onClick={onStart} className="min-h-11" data-testid="start-meeting">{closed ? "Open the meeting" : m.status === "live" ? "Resume meeting mode" : "Start meeting mode"}</Button>
      </div>
      {m.items.some((i) => i.kind === "last_actions") && (
        <Card aria-label="Last week's actions"><CardHeader title="Last week's actions" /><div className="px-4 py-3"><CarriedList meetingId={m.id} carried={m.carried} locked={closed} onClosed={() => void meet.reload()} /></div></Card>
      )}
      <ol className="space-y-3" aria-label="Agenda items">
        {m.items.filter((i) => i.kind !== "last_actions").map((it) => (
          <li key={it.id} data-item={it.kind} data-hidden={it.hidden}>
            <Card>
              <CardHeader title={<span className={it.hidden ? "text-ink-muted line-through" : ""}>{it.title}</span>}
                actions={owner && (
                  <span className="flex gap-1" data-print-hide>
                    <Button size="sm" aria-label={`Move ${it.title} up`} disabled={ids.indexOf(it.id) === 0} onClick={() => void meet.move(it.id, -1)} className="min-h-11 md:min-h-0">↑</Button>
                    <Button size="sm" aria-label={`Move ${it.title} down`} disabled={ids.indexOf(it.id) === ids.length - 1} onClick={() => void meet.move(it.id, 1)} className="min-h-11 md:min-h-0">↓</Button>
                    <Button size="sm" onClick={() => void meet.patch(it.id, { hidden: !it.hidden })} className="min-h-11 md:min-h-0">{it.hidden ? "Bring back" : "Skip"}</Button>
                  </span>)} />
              <div className="space-y-2 px-4 py-3">
                <p className="text-xs text-ink-muted">Why it is here: {it.rule}</p>
                <ItemFacts item={it} />
                <p className="text-xs text-ink-faint">Planned {clock(it.planned_seconds)}{it.added_by_owner ? " · added by the owner" : ""}</p>
              </div>
            </Card>
          </li>
        ))}
      </ol>
      {m.quiet.length > 0 && <p className="text-sm text-ink-muted" data-testid="quiet">Checked and clear this week: {m.quiet.join(", ")}.</p>}
      {owner ? <AddItem onAdd={async (t) => { await meet.addItem(t); }} /> : !closed && <p className="text-sm text-ink-muted">Only {m.owner_name || "the owner"} reorders or adds items.</p>}
      {closed && <Card><CardHeader title="Summary" /><div className="px-4 py-3"><SummaryView meeting={m} onSent={() => void meet.reload()} /></div></Card>}
    </div>
  );
}
