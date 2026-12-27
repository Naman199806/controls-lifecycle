"use client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Badge, ButtonLink } from "@/components/ui/primitives";
import { RepairAnswer } from "@/features/carry/repair-answer";
import { JobBriefCard, JobSummaryCard } from "@/features/job-notes";
import { ActionsPanel } from "./actions-panel";
import { similarIncidents } from "./api";
import { Closeout } from "./closeout";
import { STATUS_STYLE, citeLabels, liveDowntime } from "./logic";
import { QuickLog } from "./quick-log";
import { FactsCard, HandoverCard, PartsCard, SeenBefore } from "./side-panels";
import { SummaryPanel } from "./summary-panel";
import { BackUpTime } from "@/features/back-up-time/back-up-time";
import { Timeline } from "./timeline";
import type { IncidentEvent, IncidentView, Similar } from "./types";

function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  return now;
}

export function IncidentHeader({ view }: { view: IncidentView }) {
  const s = STATUS_STYLE[view.status];
  return (
    <span className="flex flex-wrap items-center gap-2 text-sm">
      <Badge tone={s.tone}>{s.label}</Badge>
      <Badge tone={view.severity <= 1 ? "danger" : view.severity === 2 ? "accent" : "neutral"}>Severity {view.severity} · {view.severity_label}</Badge>
      {view.fault_code && (view.links.fault_code
        ? <Link href={view.links.fault_code} className="font-mono text-xs text-ink underline underline-offset-2">Fault {view.fault_code}</Link>
        : <span className="font-mono text-xs text-ink">Fault {view.fault_code}</span>)}
      {view.machine_name && view.links.machine && <Link href={view.links.machine} className="text-ink-muted hover:text-ink hover:underline">{view.machine_name}</Link>}
      {view.line_name && <span className="text-ink-muted">· {view.line_name}</span>}
      <span className="text-ink-muted">· started {new Date(view.started_at).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</span>
    </span>
  );
}

/** The live incident: handover on top, one-tap logging, timeline, summary, actions, close-out, "Seen before". */
export function IncidentDetail({ view, reload }: { view: IncidentView; reload: () => void }) {
  const now = useNow();
  const [correcting, setCorrecting] = useState<{ id: string; label: string; text: string; kind: string } | null>(null);
  const [draft, setDraft] = useState<{ title: string; source_event_id: string } | null>(null);
  const [similar, setSimilar] = useState<Similar[] | null>(null);
  const labels = useMemo(() => citeLabels(view.events), [view.events]);
  const readOnly = view.status === "closed";

  useEffect(() => {
    let live = true;
    similarIncidents(view.id).then((x) => live && setSimilar(x), () => live && setSimilar([]));
    return () => { live = false; };
  }, [view.id, view.fault_code, view.machine_id]);

  const onCorrect = useCallback((e: IncidentEvent) => {
    setCorrecting({ id: e.id, label: labels.get(e.id) ?? "this entry", text: e.text, kind: e.kind });
    document.getElementById("quick-log")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [labels]);
  const onMakeAction = useCallback((e: IncidentEvent) => {
    setDraft({ title: e.text.slice(0, 300), source_event_id: e.id });
    document.getElementById("actions")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, []);

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
      <div className="min-w-0 space-y-4">
        {view.handover && view.status !== "closed" && <HandoverCard e={view.handover} />}
        <FactsCard view={view} downtime={liveDowntime(view, now)} />
        {(view.status === "open" || view.status === "monitoring") && <JobBriefCard incidentId={view.id} />}
        {!readOnly && (
          <div id="quick-log" className="scroll-mt-4">
            <QuickLog key={correcting?.id ?? "new"} incidentId={view.id} onLogged={reload} correcting={correcting} onCancelCorrect={() => setCorrecting(null)} />
          </div>
        )}
        <Timeline incidentId={view.id} events={view.events} labels={labels} readOnly={readOnly}
          onCorrect={onCorrect} onMakeAction={onMakeAction} />
      </div>
      <div className="min-w-0 space-y-4">
        <Closeout view={view} onChanged={reload} />
        {view.status !== "resolved" && view.status !== "closed" && <BackUpTime query={{ incidentId: view.id }} />}
        {view.status === "resolved" || view.status === "closed" ? (
          view.fix_text && <div className="space-y-2 rounded-lg border border-line bg-surface px-4 py-3 text-sm text-ink"><p><span className="font-semibold">Repair: </span>{view.fix_text}</p><RepairAnswer kind="incident" id={view.id} /></div>
        ) : null}
        <JobSummaryCard incidentId={view.id} status={view.status} readOnly={readOnly} />
        <SummaryPanel incidentId={view.id} summary={view.current_summary} labels={labels} readOnly={readOnly} onChanged={reload} />
        <div id="actions" className="scroll-mt-4">
          <ActionsPanel key={draft?.source_event_id ?? "none"} incidentId={view.id} actions={view.actions} labels={labels}
            readOnly={readOnly} draft={draft} onChanged={reload} />
        </div>
        <PartsCard parts={view.parts} />
        {similar && <SeenBefore items={similar} />}
        {view.machine_id && (
          <ButtonLink href={`/machines/${encodeURIComponent(view.machine_id)}/troubleshoot${view.fault_code ? `?code=${encodeURIComponent(view.fault_code)}` : ""}`} size="sm">
            Troubleshoot this machine
          </ButtonLink>
        )}
      </div>
    </div>
  );
}
