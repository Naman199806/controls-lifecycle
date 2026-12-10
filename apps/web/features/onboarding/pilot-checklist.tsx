"use client";
/** /onboard checklist for one line (brief 107): name the line and its cost of downtime, drop files, review queue,
 *  line health report, pilot tracker. Each step works with what is in; skipped files show as missing. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { cx } from "@/components/ui/primitives";
import { listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import {
  SAMPLE_NOTE, addResult, confirmResult, getHealth, getLayout, getOnboarding, getReviewQueue, getTracker, startPilot,
  updatePilot,
} from "./pilot-api";
import { DayOneStep } from "./day-one";
import { DEMO_MACHINES } from "./day-one-demo";
import { STEPS, STEP_LABEL, currentStep } from "./pilot-logic";
import { FilesStep, LineStep, ReportStep, ReviewStep, TrackerStep } from "./pilot-steps";

export function PilotChecklist({ lineId }: { lineId: string }) {
  const [tick, setTick] = useState(0);
  const reload = () => setTick((t) => t + 1);
  const layout = useLoad(getLayout, []);
  const ob = useLoad(() => getOnboarding(lineId), [lineId, tick]);
  const machines = useLoad(() => (API_CONFIGURED ? listMachines(lineId) : Promise.resolve([])), [lineId, tick]);
  const ready = !!ob.data?.ready_for_report;
  const queue = useLoad(() => (ready ? getReviewQueue(lineId) : Promise.resolve(null)), [lineId, ready, tick]);
  const health = useLoad(() => (ready ? getHealth(lineId) : Promise.resolve(null)), [lineId, ready, tick]);
  const pilotId = ob.data?.pilot?.id ?? null;
  const tracker = useLoad(() => (pilotId ? getTracker(pilotId) : Promise.resolve(null)), [pilotId, tick]);

  if (ob.error != null) return <ErrorNotice error={ob.error} />;
  if (!ob.data) return <SkeletonRows rows={6} label="Loading the checklist" />;
  const o = ob.data;
  const step = currentStep(o, !!tracker.data && tracker.data.results.length > 0);
  const done = (s: (typeof STEPS)[number]) => STEPS.indexOf(s) < STEPS.indexOf(step);

  return (
    <div className="space-y-5">
      <ol className="flex flex-wrap gap-2" aria-label="Checklist">
        {STEPS.map((s, i) => (
          <li key={s} aria-current={s === step ? "step" : undefined}
            className={cx("flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium",
              s === step ? "border-accent bg-accent-soft text-accent-strong" : done(s) ? "border-line bg-surface text-ink" : "border-line bg-surface text-ink-muted")}>
            {/* Brief 144: each chip jumps to its step, so the pilot tracker is one tap away instead of screens below. */}
            <a href={`#pilot-step-${s}`} className="flex min-h-[24px] items-center gap-2 hover:underline">
              <span className="tabular-nums">{i + 1}</span>{STEP_LABEL[s]}{done(s) && <span className="sr-only"> (done)</span>}
              {done(s) && <span aria-hidden className="text-success">✓</span>}
            </a>
          </li>
        ))}
      </ol>
      {!API_CONFIGURED && <p className="rounded bg-info-soft px-2 py-1 text-xs font-medium text-info">{SAMPLE_NOTE}</p>}

      <div id="pilot-step-line" className="scroll-mt-4"><LineStep o={o} defaultSource={layout.data?.default_cost_source ?? o.cost_source} onSave={async (body) => {
        if (o.pilot) await updatePilot(o.pilot.id, body); else await startPilot(lineId, body);
        reload();
      }} /></div>
      <div id="pilot-step-files" className="scroll-mt-4"><FilesStep o={o} machines={machines.data ?? []} onChange={reload} /></div>
      <DayOneStep lineId={lineId} machines={API_CONFIGURED ? (machines.data ?? []) : DEMO_MACHINES} />
      {!o.ready_for_report ? (
        <p className="rounded-lg border border-dashed border-line-strong bg-surface px-4 py-6 text-center text-sm text-ink-muted">
          Add a PLC project or a work-order export to build the line health report.
        </p>
      ) : (
        <>
          <div id="pilot-step-review" className="scroll-mt-4">{queue.error != null ? <ErrorNotice error={queue.error} /> : <ReviewStep q={queue.data} />}</div>
          <div id="pilot-step-report" className="scroll-mt-4">{health.error != null ? <ErrorNotice error={health.error} />
            : !health.data ? <SkeletonRows rows={5} label="Building the line health report" />
            : <ReportStep h={health.data} o={o} />}</div>
        </>
      )}
      {o.pilot && <div id="pilot-step-tracker" className="scroll-mt-4">{(tracker.error != null ? <ErrorNotice error={tracker.error} />
        : !tracker.data ? <SkeletonRows rows={3} label="Loading the pilot tracker" />
        : <TrackerStep t={tracker.data} h={health.data ?? null}
            onAdd={async (r) => { await addResult(tracker.data!.pilot.id, r); reload(); }}
            onConfirm={async (id) => { await confirmResult(id); reload(); }} />)}</div>}
    </div>
  );
}
