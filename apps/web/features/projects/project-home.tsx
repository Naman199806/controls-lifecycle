"use client";
/** Project home (brief 201): goal, line and machines, dates, budget vs spent, progress, milestones, the owner's status
 *  updates (on track / at risk / off track + a note) and the measured result from brief 124 when the project is done. */
import { useMemo, useState } from "react";
import { Badge, Button, Card, CardHeader, Field, Select, Stat } from "@/components/ui/primitives";
import { useTickets, useToday, ME } from "@/features/tickets/store";
import { HEALTH_LABEL, HEALTH_TONE, latestPost, nextMilestone, progress, progressText, riskReasons, sums, toRows } from "./board-logic";
import { useBoard } from "./board-store";
import { HEALTH_VALUES } from "./board-types";
import { budgetLine, money, targetLine } from "./logic";
import type { ProjectDetail } from "./types";

export function ProjectHome({ p }: { p: ProjectDetail }) {
  const api = useBoard(p.id, p.title);
  const { tickets } = useTickets();
  const today = useToday();
  const [goal, setGoal] = useState<string | null>(null);
  const [health, setHealth] = useState<(typeof HEALTH_VALUES)[number]>("on_track");
  const [note, setNote] = useState("");
  const rows = useMemo(() => toRows(api.data.items, tickets, api.data.board), [api.data.items, tickets, api.data.board]);
  if (!today) return null;
  const prog = progress(rows, today);
  const open = p.status !== "done" && p.status !== "dropped";
  const risks = riskReasons({ posts: api.data.posts, progress: prog, milestones: p.milestones.map((m) => ({ id: m.id, title: m.title, due_date: m.due_date, done_on: m.done_on })), today, open });
  const last = latestPost(api.data.posts);
  const next = nextMilestone(p.milestones.map((m) => ({ id: m.id, title: m.title, due_date: m.due_date, done_on: m.done_on })), today);
  const planned = sums(rows).cost;
  return (
    <div className="space-y-4" aria-label="Project home" role="region">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Progress" value={`${prog.pct}%`} hint={progressText(prog)} />
        <Stat label="Overdue items" value={prog.overdue} tone={prog.overdue ? "danger" : undefined} />
        <Stat label="Next milestone" value={next ? next.title : "None"} hint={next?.due_date} />
        <Stat label="Budget vs spent" value={p.budget == null ? "No budget" : money(p.budget)} hint={budgetLine(p)} tone={p.over_budget ? "danger" : undefined} />
      </div>
      <div role="progressbar" aria-label="Items done" aria-valuemin={0} aria-valuemax={100} aria-valuenow={prog.pct} className="h-2 overflow-hidden rounded bg-surface-sunken">
        <div style={{ width: `${prog.pct}%` }} className="h-full bg-success" />
      </div>
      {risks.length > 0 && <p role="status" data-testid="risk-flag" className="text-sm font-medium text-danger">At risk: {risks.join("; ")}.</p>}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card aria-label="Goal and scope">
          <CardHeader title="Goal and scope" />
          <div className="space-y-2 px-4 py-3 text-sm">
            <textarea aria-label="Project goal" rows={3} value={goal ?? api.data.goal} placeholder="What is this project for, in a sentence or two?" onChange={(e) => setGoal(e.target.value)}
              className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent" />
            <Button size="sm" disabled={goal === null || goal === api.data.goal} onClick={() => { api.setConfig(api.data.board, goal ?? ""); setGoal(null); }}>Save goal</Button>
            <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-2">
              {([["Scope", api.data.board.scope === "plant" ? "Plant-wide" : "One line"], ["Line", p.line_name], ["Dates", `${p.start_date ?? "no start"} to ${p.due_date ?? "no due date"}`], ["Target KPI", targetLine(p)],
                ["Planned cost of items", money(planned)], ["Template", api.data.board.template]] as const).map(([k, v]) => (
                <div key={k}><dt className="text-xs text-ink-muted">{k}</dt><dd className="text-ink">{v}</dd></div>))}
            </dl>
          </div>
        </Card>
        <Card aria-label="Status updates">
          <CardHeader title="Status updates" subtitle="Posted by the owner: on track, at risk or off track, with a note" />
          <div className="space-y-3 px-4 py-3">
            {last ? <p className="flex items-center gap-2 text-sm"><Badge tone={HEALTH_TONE[last.health]}>{HEALTH_LABEL[last.health]}</Badge><span>{last.note || "No note."}</span></p>
              : <p className="text-sm text-ink-muted">No update posted yet.</p>}
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Health"><Select aria-label="Update health" value={health} className="h-9 px-2 text-sm" onChange={(e) => setHealth(e.target.value as typeof health)}>
                {HEALTH_VALUES.map((h) => <option key={h} value={h}>{HEALTH_LABEL[h]}</option>)}</Select></Field>
              <Field label="Note"><textarea aria-label="Update note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} className="w-64 max-w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent" /></Field>
              <Button onClick={() => { api.post(health, note, p.owner_name || ME.name); setNote(""); }}>Post update</Button>
            </div>
            <ul aria-label="Owner posts" className="divide-y divide-line">
              {api.data.posts.map((s) => (
                <li key={s.id} className="py-2 text-sm"><Badge tone={HEALTH_TONE[s.health]}>{HEALTH_LABEL[s.health]}</Badge> {s.note}
                  <span className="block text-xs text-ink-faint">{s.author_name} · {s.created_at.slice(0, 10)}</span></li>))}
            </ul>
          </div>
        </Card>
      </div>
      <Card aria-label="Measured result">
        <CardHeader title="Measured result" subtitle="From the line's data by fixed rules (brief 124)" />
        <p className="px-4 py-3 text-sm text-ink">{p.result_headline ? <span data-testid="home-result">{p.result_headline}</span> : <span className="text-ink-muted">{p.status === "done" ? "No result saved yet." : "Measured when the project is marked done."}</span>}</p>
      </Card>
    </div>
  );
}
