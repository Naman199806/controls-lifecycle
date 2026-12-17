"use client";
/** /goals (brief 225): how a company goal flows down to each person, coloured by on track, at risk or off track.
 *  The status is a fixed rule (the trend against the target and date). */
import Link from "next/link";
import { useState } from "react";
import { Dialog } from "@/components/ui/dialog";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Details } from "@/components/ui/page-parts";
import { Button, Card, Field, PageHeader, Select } from "@/components/ui/primitives";
import { PageSkeleton } from "@/components/ui/skeleton";
import { NextStep } from "@/features/empty-states";
import { useLoad } from "@/features/plants/use-load";
import { closePeriod, copyForward, getMeta, listGoals, saveSettings } from "./api";
import { GoalPanel, StatusBadge } from "./goal-panel";
import { buildTree, targetLine } from "./logic";
import { NewGoalForm } from "./new-goal-form";
import type { Goal, Meta, Period } from "./types";

const nextDay = (iso: string) => new Date(Date.parse(`${iso}T00:00:00Z`) + 86_400_000).toISOString().slice(0, 10);

function Admin({ meta, period, onChanged }: { meta: Meta; period: Period | null; onChanged: () => void }) {
  const [err, setErr] = useState<unknown>(null);
  const run = async (fn: () => Promise<unknown>) => { setErr(null); try { await fn(); onChanged(); } catch (e) { setErr(e); } };
  return (
    <Details summary="Periods and visibility">
      <div className="space-y-3 text-sm">
        <Field label="Goal periods">
          <Select value={meta.settings.period_kind} onChange={(e) => run(() => saveSettings({ ...meta.settings, period_kind: e.target.value as "quarterly" | "yearly" }))}>
            <option value="quarterly">Quarterly</option><option value="yearly">Yearly</option>
          </Select>
        </Field>
        <label className="flex items-center gap-2 text-ink">
          <input type="checkbox" checked={meta.settings.peers_see_goals} onChange={(e) => run(() => saveSettings({ ...meta.settings, peers_see_goals: e.target.checked }))} />
          Peers can see each other&apos;s goals
        </label>
        {period && (
          <div className="flex flex-wrap gap-2">
            {!period.closed_at && <Button onClick={() => { if (window.confirm(`Close ${period.name}? It becomes read-only.`)) run(() => closePeriod(period.id)); }}>Close {period.name}</Button>}
            <Button onClick={() => run(() => copyForward(period.id, nextDay(period.ends_on)))}>Copy goals to the next period</Button>
          </div>
        )}
        {err != null && <ErrorNotice error={err} />}
      </div>
    </Details>
  );
}

export function GoalsPage() {
  const [periodId, setPeriodId] = useState("");
  const [open, setOpen] = useState<Goal | null>(null);
  const [adding, setAdding] = useState(false);
  const meta = useLoad(getMeta, []);
  const list = useLoad(() => listGoals(periodId), [periodId]);
  const reload = () => { list.reload(); meta.reload(); };
  const rows = list.data ? buildTree(list.data.goals) : [];
  const period = list.data?.period ?? null;
  return (
    <>
      <PageHeader title="Goals" description="How the company's goals flow down to each person, and whether each is on track."
        actions={<><Link href="/me/scorecard" className="text-sm underline">My scorecard</Link>
          <Button variant="primary" onClick={() => setAdding(true)} disabled={!meta.data || !!period?.closed_at}>New goal</Button></>} />
      {(list.error ?? meta.error) != null && <ErrorNotice error={list.error ?? meta.error} />}
      {meta.data && meta.data.periods.length > 1 && (
        <div className="mb-3 max-w-xs">
          <Field label="Period">
            <Select value={periodId || period?.id || ""} onChange={(e) => setPeriodId(e.target.value)}>
              {meta.data.periods.map((p) => <option key={p.id} value={p.id}>{p.name}{p.closed_at ? " (closed)" : ""}</option>)}
            </Select>
          </Field>
        </div>
      )}
      {period?.closed_at && <p className="mb-3 text-sm text-ink-muted">{period.name} is closed and read-only.</p>}
      {!list.data && !list.error && <PageSkeleton label="Loading goals" />}
      {list.data && rows.length === 0 && <NextStep step="setGoal" title="No goals yet" why="Start with a company or plant goal, then split it down, so each person sees what their work moves."
        allowed={period?.closed_at || !meta.data ? false : undefined} onAction={() => setAdding(true)} />}
      {rows.length > 0 && (
        <Card>
          <ul aria-label="Goal cascade" className="divide-y divide-line">
            {rows.map(({ goal, depth }) => (
              <li key={goal.id}>
                <button type="button" onClick={() => setOpen(goal)} className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 py-3 pr-4 text-left hover:bg-surface-sunken"
                  style={{ paddingLeft: `${1 + Math.min(depth, 6) * 1.1}rem` }} data-depth={depth}>
                  <StatusBadge goal={goal} />
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium text-ink">{goal.owner_name}: {goal.title}</span>
                    <span className="block text-xs text-ink-muted">{targetLine(goal)}</span>
                  </span>
                  {goal.needs_my_answer && <span className="text-xs font-medium text-accent-strong">Needs your answer</span>}
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {meta.data?.is_admin && <div className="mt-4"><Admin meta={meta.data} period={period} onChanged={reload} /></div>}
      {meta.data && <GoalPanel goal={open} meta={meta.data} onClose={() => setOpen(null)} onChanged={reload} />}
      <Dialog open={adding} onOpenChange={setAdding} title="New goal" sheet>
        {meta.data && <NewGoalForm meta={meta.data} onSaved={() => { setAdding(false); reload(); }} />}
      </Dialog>
    </>
  );
}
