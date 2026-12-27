"use client";
/** Daily meeting board (SQDC) for one line: tiles for the last 24 h, a 7-day trend, the top 3 problems with owner
 *  and due date, and the action list (carried from earlier meetings, overdue in red). Actions linked to an incident
 *  are the incident's own items. `big` is the meeting-room TV: larger type, no forms, refreshes itself. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select, cx } from "@/components/ui/primitives";
import { addMeetingAction, updateMeetingAction } from "./api";
import { CATEGORY_LABELS, STATE_LABELS, dueText, shiftHref, sortActions } from "./logic";
import { SqdcTiles, TrendGrid } from "./sqdc-tiles";
import { DowntimeSource } from "@/components/metric/downtime-source";
import type { Category, MeetingBoard, NewMeetingAction, Problem } from "./types";

const STATE_TONE = { overdue: "danger", open: "neutral", done: "success", cancelled: "neutral" } as const;

export function MeetingBoardView({ board, big = false, onReload }: { board: MeetingBoard; big?: boolean; onReload: () => void }) {
  const [draft, setDraft] = useState<NewMeetingAction | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try { await fn(); onReload(); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  const actions = sortActions(board.actions);
  return (
    <div className={cx("space-y-4", big && "space-y-6")}>
      {board.calendar_is_default && !big && (
        <p className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-xs text-ink-muted">
          This line uses the default calendar (three 8 h shifts, UTC) and no plan: set its shifts, plan and thresholds in
          the shift calendar to make Delivery and Cost meaningful.
        </p>
      )}
      {error != null && <ErrorNotice error={error} />}

      <section aria-label="SQDC, last 24 hours">
        <h2 className={cx("mb-2 font-semibold text-ink", big ? "text-2xl" : "text-sm")}>Last 24 hours</h2>
        <SqdcTiles tiles={board.tiles} big={big} />
      </section>

      <div className={cx("grid gap-4", big ? "xl:grid-cols-[1fr_2fr]" : "lg:grid-cols-[1fr_2fr]")}>
        <Card>
          <CardHeader title={<span className={big ? "text-xl" : undefined}>Last 7 days</span>} subtitle="✓ on target · ✕ off target · – no data" />
          <div className="px-3 py-2"><TrendGrid days={board.trend} big={big} /></div>
        </Card>
        <Card>
          <CardHeader title={<span className={big ? "text-xl" : undefined}>Top problems</span>} subtitle="Biggest unplanned losses, last 24 h (rules.kpi)" />
          <div className="px-4 pt-2"><DowntimeSource down={board.downtime} lineId={board.line.id} /></div>
          {board.problems.length === 0 ? (
            <div className="px-4 py-3"><EmptyState title="No unplanned stops in the last 24 h" body="Import a stop log or work orders to see the losses here." /></div>
          ) : (
            <ol className="divide-y divide-line">
              {board.problems.map((p, i) => <ProblemRow key={p.key} p={p} n={i + 1} big={big} today={board.today}
                onAssign={() => setDraft({ title: "", problem_key: p.key, category: "delivery" })} />)}
            </ol>
          )}
        </Card>
      </div>

      <Card>
        <CardHeader title={<span className={big ? "text-xl" : undefined}>Actions</span>}
          subtitle={`${board.overdue} overdue · ${board.carried} carried from earlier meetings`}
          actions={!big && <Button size="sm" variant="primary" onClick={() => setDraft({ title: "", category: "other" })}>New action</Button>} />
        {draft && !big && <ActionForm draft={draft} board={board} busy={busy} onCancel={() => setDraft(null)}
          onSave={(body) => act(async () => { await addMeetingAction(board.line.id, body); setDraft(null); })} />}
        {actions.length === 0 ? (
          <div className="px-4 py-3"><EmptyState title="No open actions" body="Raise one from a problem above, or link an incident's action item." /></div>
        ) : (
          <ul className="divide-y divide-line">
            {actions.map((a) => (
              <li key={a.id} className={cx("flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2",
                a.state === "overdue" && "bg-danger-soft/60", big ? "text-lg" : "text-sm")}>
                <Badge tone={STATE_TONE[a.state]}>{STATE_LABELS[a.state]}</Badge>
                <span className={cx("min-w-0 flex-1", a.status !== "open" && "text-ink-muted line-through")}>
                  {a.title}
                  {a.incident_href && <> · <Link href={a.incident_href} className="text-ink-muted underline">{a.incident_title}</Link></>}
                </span>
                <span className="text-ink-muted">{CATEGORY_LABELS[a.category]}</span>
                <span className="text-ink-muted">{a.owner_name ?? "No owner"}</span>
                <span className={cx("tabular-nums", a.state === "overdue" ? "font-medium text-danger" : "text-ink-muted")}>
                  {a.status === "open" ? dueText(a.due_on, board.today) : a.done_at ? `Done ${a.done_at.slice(0, 10)}` : "Cancelled"}
                </span>
                {a.carried && <Badge tone="info">Carried</Badge>}
                {!big && a.status === "open" && (
                  <Button size="sm" disabled={busy} onClick={() => act(() => updateMeetingAction(a.id, { status: "done" }))}>Mark done</Button>
                )}
              </li>
            ))}
          </ul>
        )}
        {!big && board.incident_actions.length > 0 && (
          <div className="border-t border-line px-4 py-3">
            <p className="mb-2 text-xs font-medium text-ink-muted">Open incident items on this line</p>
            <ul className="space-y-1.5">
              {board.incident_actions.map((x) => (
                <li key={x.id} className="flex flex-wrap items-center gap-2 text-sm">
                  <span className="min-w-0 flex-1">{x.title} · <Link href={x.incident_href} className="text-ink-muted underline">{x.incident_title}</Link></span>
                  <Button size="sm" disabled={busy} onClick={() => setDraft({ incident_action_id: x.id, category: "delivery", title: x.title })}>
                    Add to the meeting list
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </Card>

      {board.last_report && !big && (
        <p className="text-xs text-ink-muted">
          Last shift report: <Link className="underline" href={shiftHref(board.line.id, board.last_report.id)}>
            Shift {board.last_report.shift_name}, {board.last_report.shift_day}</Link> ({board.last_report.status})
        </p>
      )}
    </div>
  );
}

function ProblemRow({ p, n, big, today, onAssign }: { p: Problem; n: number; big: boolean; today: string; onAssign: () => void }) {
  return (
    <li className={cx("flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5", big ? "text-lg" : "text-sm")}>
      <span className="w-5 font-semibold tabular-nums text-ink-faint">{n}</span>
      <span className="min-w-0 flex-1">
        {p.machine_href ? <Link href={p.machine_href} className="font-medium text-ink hover:underline">{p.label}</Link>
          : <span className="font-medium text-ink">{p.label}</span>}
        <span className="ml-2 tabular-nums text-ink-muted">{p.minutes} min · {p.events} stops</span>
      </span>
      {p.action ? (
        <span className={cx("text-ink-muted", p.action.state === "overdue" && "font-medium text-danger")}>
          {p.action.owner_name ?? "No owner"} · {dueText(p.action.due_on, today)}
        </span>
      ) : big ? <span className="text-ink-faint">No owner yet</span> : (
        <Button size="sm" onClick={onAssign}>Assign owner</Button>
      )}
    </li>
  );
}

function ActionForm({ draft, board, busy, onSave, onCancel }: {
  draft: NewMeetingAction; board: MeetingBoard; busy: boolean; onSave: (b: NewMeetingAction) => void; onCancel: () => void;
}) {
  const [title, setTitle] = useState(draft.title ?? "");
  const [owner, setOwner] = useState("");
  const [due, setDue] = useState("");
  const [category, setCategory] = useState<Category>(draft.category ?? "other");
  const linked = !!draft.incident_action_id;
  const problem = board.problems.find((p) => p.key === draft.problem_key);
  return (
    <form className="grid gap-3 border-b border-line bg-surface-sunken px-4 py-3 md:grid-cols-[2fr_1fr_1fr_1fr_auto]"
      onSubmit={(e) => {
        e.preventDefault();
        onSave({ ...draft, title: linked ? "" : title.trim(), owner_name: owner.trim() || null, due_on: due || null, category });
      }}>
      <Field label={problem ? `Action on: ${problem.label}` : linked ? "Incident item (same action on both lists)" : "Action"}>
        <Input value={title} onChange={(e) => setTitle(e.target.value)} required={!linked} disabled={linked} maxLength={300} />
      </Field>
      <Field label="Owner"><Input value={owner} onChange={(e) => setOwner(e.target.value)} maxLength={120} /></Field>
      <Field label="Due date"><Input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
      <Field label="SQDC">
        <Select value={category} onChange={(e) => setCategory(e.target.value as Category)}>
          {(Object.keys(CATEGORY_LABELS) as Category[]).map((c) => <option key={c} value={c}>{CATEGORY_LABELS[c]}</option>)}
        </Select>
      </Field>
      <div className="flex items-end gap-2">
        <Button type="submit" variant="primary" disabled={busy || (!linked && !title.trim())}>Save</Button>
        <Button onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}
