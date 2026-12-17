"use client";
/** Health from facts, and this week's update (brief 238): drafted from facts, edited by the owner, then posted. */
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card, CardHeader, Field, Select } from "@/components/ui/primitives";
import { HEALTH_LABEL } from "@/features/projects/board-logic";
import { loadBoard } from "@/features/projects/board-server";
import { useBoard } from "@/features/projects/board-store";
import { HEALTH_VALUES } from "@/features/projects/board-types";
import type { ProjectDetail } from "@/features/projects/types";
import { useToday } from "@/features/tickets/store";
import { getWeeklyUpdate, HEALTH_USES_API, postWeeklyUpdate, saveWeeklyUpdate, useHealth, type WeeklyUpdate } from "./api";
import { HealthBadge } from "./badge";
import { draftUpdate, weekStart } from "./draft";

export function HealthAndUpdate({ p }: { p: ProjectDetail }) {
  const board = useBoard(p.id, p.title);
  const today = useToday();
  const health = useHealth([p.id], `${p.updated_at}:${p.status}:${board.data.posts.length}:${JSON.stringify(p.milestones)}`)[p.id];
  const open = p.status === "planned" || p.status === "in_progress";
  const [saved, setSaved] = useState<WeeklyUpdate | null>(null);
  const [edit, setEdit] = useState<Partial<WeeklyUpdate>>({});
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => {
    if (HEALTH_USES_API && open) getWeeklyUpdate(p.id).then(setSaved).catch(setErr);
  }, [p.id, open]);

  let draft = saved;
  if (!HEALTH_USES_API && !saved && open && today && health?.health) {
    const week = weekStart(today);
    draft = {
      week_start: week, health: health.health, edited: false, posted_at: null,
      body: draftUpdate({
        health, week, next: health.next_milestone,
        closed: board.data.items.filter((i) => board.data.board.statuses.find((s) => s.key === i.status)?.done).map((i) => i.title),
        milestonesDone: p.milestones.filter((m) => m.done_on).map((m) => m.title),
      }),
    };
  }
  const shown = draft ? { ...draft, ...edit } : null;
  const post = async () => {
    if (!shown) return;
    setErr(null);
    try {
      if (HEALTH_USES_API) {
        if (Object.keys(edit).length) await saveWeeklyUpdate(p.id, shown);
        setSaved(await postWeeklyUpdate(p.id, shown.week_start, p.owner_name));
        await loadBoard(p.id);
      } else {
        board.post(shown.health, shown.body, p.owner_name);
        setSaved({ ...shown, posted_at: new Date().toISOString() });
      }
      setEdit({});
    } catch (e) { setErr(e); }
  };
  return (
    <>
      <Card aria-label="Health from facts">
        <CardHeader title="Health from facts" subtitle="Milestones, blocking tickets, the KPI against its goal and days since the last update" />
        <div className="space-y-1 px-4 py-3 text-sm">
          <HealthBadge value={health} reason={false} />
          {health && <p className="text-ink" data-testid="health-reason">{health.reason}</p>}
          {health?.kpi && <p className="text-ink-muted">{health.kpi.label}: {health.kpi.previous.toFixed(1)} to {health.kpi.latest.toFixed(1)} {health.kpi.unit}</p>}
        </div>
      </Card>
      {open && (
        <Card aria-label="Weekly update">
          <CardHeader title="Weekly update" subtitle="Drafted on Monday from the facts. Edit it, then post it. No AI writes it." />
          <div className="space-y-2 px-4 py-3">
            {shown?.posted_at ? <p className="text-sm text-ink-muted">The update for the week of {shown.week_start} is posted.</p> : shown ? (
              <>
                <textarea aria-label="Weekly update text" rows={6} maxLength={2000} value={shown.body} onChange={(e) => setEdit((v) => ({ ...v, body: e.target.value }))}
                  className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent" />
                <div className="flex flex-wrap items-end gap-2">
                  <Field label="Health in the post"><Select aria-label="Health in the post" value={shown.health} onChange={(e) => setEdit((v) => ({ ...v, health: e.target.value as WeeklyUpdate["health"] }))}>
                    {HEALTH_VALUES.map((h) => <option key={h} value={h}>{HEALTH_LABEL[h]}</option>)}</Select></Field>
                  <Button variant="primary" disabled={!shown.body.trim()} onClick={post}>Post weekly update</Button>
                </div>
              </>
            ) : <p className="text-sm text-ink-muted">No draft yet.</p>}
            {err != null && <ErrorNotice error={err} />}
          </div>
        </Card>
      )}
    </>
  );
}
