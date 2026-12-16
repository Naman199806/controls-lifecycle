"use client";
/** One goal: agree it, change it, split it down, check in, and see every change. */
import { useState } from "react";
import { Dialog } from "@/components/ui/dialog";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Field, Input } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { useLoad } from "@/features/plants/use-load";
import { answerGoal, changeGoal, getGoal } from "./api";
import { CheckInForm } from "./check-in-form";
import { HEALTH_LABEL, statusBadge, targetLine, trendLine } from "./logic";
import { NewGoalForm } from "./new-goal-form";
import type { Goal, Meta } from "./types";

export function StatusBadge({ goal }: { goal: Goal }) {
  const b = statusBadge(goal);
  return <Badge tone={b.tone}>{b.label}</Badge>;
}

function Body({ id, meta, onChanged }: { id: string; meta: Meta; onChanged: () => void }) {
  const detail = useLoad(() => getGoal(id), [id]);
  const [note, setNote] = useState("");
  const [target, setTarget] = useState("");
  const [splitting, setSplitting] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  if (detail.error) return <ErrorNotice error={detail.error} />;
  if (!detail.data) return <Loading />;
  const { goal, cascade, checkins, history, prefill } = detail.data;
  const changed = () => { detail.reload(); onChanged(); };
  async function run(fn: () => Promise<unknown>) {
    setErr(null);
    try { await fn(); setNote(""); setTarget(""); changed(); } catch (e) { setErr(e); }
  }
  return (
    <div className="space-y-5">
      <div className="space-y-1 text-sm">
        <p className="flex flex-wrap items-center gap-2"><StatusBadge goal={goal} /><span className="text-ink-muted">{goal.owner_name} · {goal.person_name}</span></p>
        <p className="text-ink">{targetLine(goal)}</p>
        <p className="text-ink-muted">{trendLine(goal)}</p>
      </div>
      {err != null && <ErrorNotice error={err} />}

      {goal.needs_my_answer && (
        <section aria-label="Your answer" className="space-y-2">
          <Field label="Note (needed to send back)"><Input value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} /></Field>
          <div className="flex gap-2">
            <Button variant="primary" onClick={() => run(() => answerGoal(id, true, note))}>Accept</Button>
            <Button disabled={!note.trim()} onClick={() => run(() => answerGoal(id, false, note))}>Send back</Button>
          </div>
        </section>
      )}

      {goal.can_edit && goal.kpi_key && (
        <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); run(() => changeGoal(id, { target: Number(target), note })); }}>
          <Field label="New target"><Input type="number" step="any" value={target} onChange={(e) => setTarget(e.target.value)} /></Field>
          <Button type="submit" disabled={target === ""}>Change and ask again</Button>
        </form>
      )}

      {cascade && <p role="status" className={`rounded-md px-3 py-2 text-sm ${cascade.ok ? "bg-success-soft text-success" : "bg-accent-soft text-accent-strong"}`}>{cascade.message}</p>}
      {goal.can_edit && (splitting
        ? <NewGoalForm meta={meta} parent={goal} onSaved={() => { setSplitting(false); changed(); }} />
        : <Button onClick={() => setSplitting(true)}>Split down to a report</Button>)}

      {goal.can_check_in && <section><h3 className="mb-2 text-sm font-semibold text-ink">Check in</h3><CheckInForm goalId={id} prefill={prefill} onSaved={changed} /></section>}

      {checkins.length > 0 && (
        <section aria-label="Check-ins">
          <h3 className="mb-1 text-sm font-semibold text-ink">Check-ins</h3>
          <ul className="space-y-2 text-sm">
            {checkins.map((c) => <li key={c.id}><span className="font-medium text-ink">{c.period_start} · {HEALTH_LABEL[c.health]}</span><p className="text-ink-muted">{c.note}</p></li>)}
          </ul>
        </section>
      )}
      {history.length > 0 && (
        <section aria-label="History">
          <h3 className="mb-1 text-sm font-semibold text-ink">History</h3>
          <ul className="space-y-1 text-xs text-ink-muted">
            {history.map((h) => <li key={h.id}>{h.at.slice(0, 10)} · {h.action.replace("_", " ")} by {h.actor_name}{h.note ? `: ${h.note}` : ""}</li>)}
          </ul>
        </section>
      )}
    </div>
  );
}

export function GoalPanel({ goal, meta, onClose, onChanged }: { goal: Goal | null; meta: Meta; onClose: () => void; onChanged: () => void }) {
  return (
    <Dialog open={goal !== null} onOpenChange={(o) => { if (!o) onClose(); }} title={goal?.title ?? "Goal"} sheet>
      {goal && <Body key={goal.id} id={goal.id} meta={meta} onChanged={onChanged} />}
    </Dialog>
  );
}
