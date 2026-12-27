"use client";
/**
 * Line story (brief 104): what a manager wants from a line. KPI trend, loss Pareto, the week in words ("what
 * happened, why, what we are doing", every number from a rule and cited), the top improvement with its payback and
 * the roadmap risk. On request, Ask the line writes an AI explanation that cites the same records. No device
 * tables, no controller detail, no part numbers here; engineers find those under the machines.
 */
import Link from "next/link";
import { useState } from "react";
import { MetricCard } from "@/components/metric/metric-card";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Stat } from "@/components/ui/primitives";
import { askLine } from "@/features/line-assistant/api";
import type { LineAnswer } from "@/features/line-assistant/types";
import { OeeTrendChart, ParetoChart } from "@/features/kpis/charts";
import { costText, fromRatio, minutesText } from "@/features/metric-source/format";
import { listIncidents } from "@/features/incidents/api";
import { listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listProposals } from "@/features/proposals/api";
import { getLineRoadmap } from "@/features/roadmap/api";
import { API_CONFIGURED } from "@/lib/api";
import { lineKpis } from "./load";
import { DowntimeSource } from "@/components/metric/downtime-source";
import { abnormalDowntime, ABNORMAL_RULE, downtimeCost, recentDowntime } from "./scorecard";
import { topImprovement, weekStory } from "./story";

const QUESTION = "What happened on this line this week, why, and what are we doing about it?";
const enc = encodeURIComponent;

export function LineStory({ lineId, lineName }: { lineId: string; lineName: string }) {
  const data = useLoad(async () => {
    const soft = <T,>(p: Promise<T>) => p.catch(() => null);
    const [month, week, machines, incidents, proposals, roadmap] = await Promise.all([
      lineKpis(lineId, lineName, 30), lineKpis(lineId, lineName, 7), soft(listMachines(lineId)),
      soft(listIncidents({ status: ["open", "monitoring"] })), soft(listProposals(lineId)), soft(getLineRoadmap(lineId)),
    ]);
    const ids = new Set((machines ?? []).map((m) => m.id));
    const open = incidents ? incidents.items.filter((i) => i.line_id === lineId || (i.machine_id != null && ids.has(i.machine_id))).length : null;
    const cost = week ? downtimeCost(week.pareto_machine, Object.fromEntries((machines ?? []).map((m) => [m.id, m.downtime_cost_per_hour]))) : null;
    return { month, week, open, cost, proposal: proposals ? topImprovement(proposals.items) : null, roadmap };
  }, [lineId, lineName]);
  const [ai, setAi] = useState<{ busy: boolean; answer: LineAnswer | null; error: unknown }>({ busy: false, answer: null, error: null });

  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={6} label="Loading the line story" />;
  const { month, week, open, cost, proposal, roadmap } = data.data;
  const trend = month?.trend ?? [];
  const downtime = week?.downtime?.minutes ?? (trend.length ? recentDowntime(trend, 7) : null);
  const story = weekStory({ week, cost, downtimeMinutes: downtime, proposal, openIncidents: open });
  const abnormal = abnormalDowntime(trend);
  const approved = roadmap?.scenarios.find((s) => s.status === "approved") ?? null;

  const explain = async () => {
    setAi({ busy: true, answer: null, error: null });
    try { setAi({ busy: false, answer: await askLine(lineId, QUESTION), error: null }); }
    catch (e) { setAi({ busy: false, answer: null, error: e }); }
  };

  return (
    <div className="space-y-6">
      {abnormal?.abnormal && (
        <div role="alert" className="rounded-lg border border-danger bg-danger-soft px-4 py-3 text-sm">
          <p className="font-semibold text-danger">Abnormal downtime today: {minutesText(abnormal.todayMinutes)} vs a median of {minutesText(abnormal.medianMinutes ?? 0)} a day.</p>
          <p className="text-xs text-ink-muted">{ABNORMAL_RULE}</p>
        </div>
      )}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <MetricCard kpi="oee" label="OEE this week" value={fromRatio(week?.current.oee)} previous={fromRatio(week?.previous.oee)} owner={{ id: lineId, name: lineName }} period="last 7 days" context />
        <MetricCard kpi="downtime_minutes" label="Downtime this week" value={downtime} owner={{ id: lineId, name: lineName }} period="last 7 days" />
        <Stat label="Downtime cost" value={costText(cost?.cost ?? null)} hint={cost && cost.cost != null && cost.costedMinutes < cost.totalMinutes ? "Some machines have no rate set" : undefined} />
        <Stat label="Open incidents" value={open ?? "—"} tone={open ? "danger" : undefined} />
      </div>
      <DowntimeSource down={week?.downtime} lineId={lineId} />

      <Card>
        <CardHeader title="This week" subtitle="Every number comes from a fixed calculation; the source is named after each line." />
        <div className="grid gap-4 px-4 py-3 md:grid-cols-3">
          {story.map((part) => (
            <section key={part.heading} aria-label={part.heading}>
              <h3 className="text-sm font-semibold text-ink">{part.heading}</h3>
              {part.facts.length === 0 ? <p className="mt-1 text-sm text-ink-muted">Not enough data yet.</p> : (
                <ul className="mt-1 space-y-1.5 text-sm text-ink">
                  {part.facts.map((f) => <li key={f.text}>{f.text} <span className="text-xs text-ink-faint">[{f.source}]</span></li>)}
                </ul>
              )}
            </section>
          ))}
        </div>
        <div className="border-t border-line px-4 py-3">
          {ai.answer ? (
            <div className="space-y-2 text-sm">
              <div className="flex items-center gap-2"><Badge tone="info">AI explanation</Badge><span className="text-xs text-ink-muted">Proposes and explains; the numbers above are the calculated ones.</span></div>
              {ai.answer.refused ? <p className="text-ink-muted">{ai.answer.refusal}</p> : <p className="whitespace-pre-line text-ink">{ai.answer.summary}</p>}
              {ai.answer.citations.length > 0 && <p className="text-xs text-ink-muted">Sources: {ai.answer.citations.map((c) => c.label).join(" · ")}</p>}
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <Button onClick={explain} disabled={ai.busy}>{ai.busy ? "Writing…" : "Explain this week (AI)"}</Button>
              <span className="text-xs text-ink-muted">Ask the line writes the story in plain words and cites its records.</span>
            </div>
          )}
          {ai.error != null && <div className="mt-2"><ErrorNotice error={ai.error} /></div>}
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="OEE trend" subtitle={`Daily OEE, last ${trend.length} days`} />
          <div className="px-4 py-3">{trend.length ? <OeeTrendChart days={trend} lineId={lineId} /> : <p className="text-sm text-ink-muted">No KPI data yet.</p>}</div>
        </Card>
        <Card>
          <CardHeader title="Where the time went" subtitle="Unplanned stop minutes by reason this week" />
          <div className="px-4 py-3">{week?.pareto_reason.length ? <ParetoChart losses={week.pareto_reason} /> : <p className="text-sm text-ink-muted">No unplanned stops recorded.</p>}</div>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="Top improvement" subtitle="The open proposal with the best payback" />
          <div className="px-4 py-3 text-sm">
            {proposal ? (
              <>
                <p className="font-medium text-ink">{proposal.title}</p>
                <p className="mt-1 text-ink-muted">
                  {proposal.status === "accepted" ? "Accepted" : "Proposed"} · payback {proposal.payback.payback_months?.low != null ? `${proposal.payback.payback_months.low}–${proposal.payback.payback_months.high ?? proposal.payback.payback_months.low} months` : "not calculated yet"}
                  {proposal.payback.annual_benefit?.low != null ? ` · ${costText(proposal.payback.annual_benefit.low)}+ a year` : ""}
                </p>
                <Link className="mt-2 inline-block text-accent-strong hover:underline" href={`/lines/${enc(lineId)}/proposals`}>All improvements</Link>
              </>
            ) : <p className="text-ink-muted">No open improvement proposals yet.</p>}
          </div>
        </Card>
        <Card>
          <CardHeader title="Roadmap risk" subtitle="Obsolescence risk on this line and the plan for it" />
          <div className="px-4 py-3 text-sm">
            {roadmap ? (
              <>
                <p className="text-ink">Risk score now: <span className="font-semibold tabular-nums">{Math.round(roadmap.packages.risk_now)}</span> across {roadmap.packages.packages.length} upgrade package{roadmap.packages.packages.length === 1 ? "" : "s"}.</p>
                <p className="mt-1 text-ink-muted">{approved ? `Approved plan: ${approved.name}.` : roadmap.scenarios.length ? `${roadmap.scenarios.length} draft plan${roadmap.scenarios.length === 1 ? "" : "s"}, none approved yet.` : "No plan drafted yet."}</p>
                <Link className="mt-2 inline-block text-accent-strong hover:underline" href={`/lines/${enc(lineId)}/roadmap`}>Open the roadmap</Link>
              </>
            ) : <p className="text-ink-muted">Roadmap not available.</p>}
          </div>
        </Card>
      </div>
      {!API_CONFIGURED && <p className="text-xs text-ink-faint">Sample data (offline demo).</p>}
    </div>
  );
}
