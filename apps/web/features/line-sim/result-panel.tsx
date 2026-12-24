"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { applyRunToProposal } from "./api";
import { AxisTicks, RangeBar, StationCompare, StationLegend } from "./charts";
import { changeText, minutesRange, oeeAxis, rangeText } from "./logic";
import { ratioText } from "@/features/metric-source/format";
import type { LineModel, SimRun } from "./types";
import { Needs } from "@/features/write-access/needs";

function Tile({ label, value, hint }: { label: string; value: React.ReactNode; hint?: React.ReactNode }) {
  return (
    <div className="rounded-md border border-line px-3 py-2">
      <div className="text-xs font-medium text-ink-muted">{label}</div>
      <div className="mt-0.5 text-lg font-semibold tabular-nums text-ink">{value}</div>
      {hint && <div className="text-xs text-ink-faint">{hint}</div>}
    </div>
  );
}

/** One what-if run: OEE before and after with P10-P90, the gain, recovered minutes, and the bottleneck. */
export function ResultPanel({ run, model, lineId }: { run: SimRun; model: LineModel; lineId: string }) {
  const res = run.result;
  const [applied, setApplied] = useState<"idle" | "busy" | "done" | string>("idle");
  if (!res) return null;
  const axis = oeeAxis(res.baseline.oee, res.scenario.oee);
  const apply = async () => {
    setApplied("busy");
    try { await applyRunToProposal(run.id); setApplied("done"); }
    catch (e) { setApplied(e instanceof Error ? e.message : "Could not update the proposal"); }
  };
  return (
    <Card>
      <CardHeader title={run.label || "What-if"}
        subtitle={<span>Simulated on this line&apos;s model · {run.replications} runs of {Math.round(run.horizon_minutes).toLocaleString("en-US")} planned minutes</span>}
        actions={<Badge tone="info">Simulation · rule-based, seeded</Badge>} />
      <div className="space-y-5 px-4 py-4">
        {run.warnings.length > 0 && (
          <ul className="space-y-1 rounded-md border border-danger/30 bg-danger-soft px-3 py-2 text-sm text-ink">
            {run.warnings.map((w) => <li key={w}>{w}</li>)}
          </ul>
        )}
        <section aria-label="Line OEE before and after">
          <h3 className="mb-2 text-sm font-semibold text-ink">Line OEE</h3>
          <div className="space-y-2">
            <RangeBar label="Now" stat={res.baseline.oee} axis={axis} tone="muted" />
            <RangeBar label="After" stat={res.scenario.oee} axis={axis} tone="accent" />
            <AxisTicks axis={axis} />
          </div>
          <p className="mt-1 text-xs text-ink-faint">Bar: P10 to P90 of the runs; tick: median.</p>
        </section>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Tile label="OEE change" value={rangeText(res.delta_oee_points, 1, " pts")} hint="P10 to P90, paired runs" />
          <Tile label="Good units per hour" value={rangeText(res.delta_throughput_per_hour, 0)}
            hint={`now ${Math.round(res.baseline.throughput_per_hour.p50).toLocaleString("en-US")} per hour`} />
          <Tile label="Recovered per week" value={minutesRange(res.recovered_minutes_per_week)}
            hint="extra good units × ideal cycle" />
        </div>
        <section aria-label="Bottleneck">
          <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-sm font-semibold text-ink">Bottleneck</h3>
            <StationLegend />
          </div>
          <p className="mb-3 text-sm text-ink">
            {res.bottleneck_shifted
              ? <>Moves from <strong>{res.baseline.bottleneck.name}</strong> to <strong>{res.scenario.bottleneck.name}</strong>.</>
              : <>Now <strong>{res.baseline.bottleneck.name}</strong> limits the line ({ratioText(res.baseline.bottleneck.share)} of runs); after the change, <strong>{res.scenario.bottleneck.name}</strong> ({ratioText(res.scenario.bottleneck.share)}).</>}
          </p>
          <StationCompare before={res.baseline.stations} after={res.scenario.stations}
            beforeKey={res.baseline.bottleneck.key} afterKey={res.scenario.bottleneck.key} />
        </section>
        <section aria-label="Changes simulated">
          <h3 className="mb-1 text-sm font-semibold text-ink">Changes simulated</h3>
          <ul className="list-disc space-y-0.5 pl-5 text-sm text-ink">
            {run.changes.map((c, i) => <li key={i}>{changeText(c, model)}</li>)}
          </ul>
        </section>
        {run.proposal_id && (
          <div className="flex flex-wrap items-center gap-3 rounded-md bg-surface-sunken px-3 py-2 text-sm">
            <span className="text-ink">Use these recovered minutes in the proposal&apos;s payback instead of the estimate.</span>
            <Needs action="projects.edit">
              <Button size="sm" variant="primary" onClick={apply} disabled={applied === "busy" || applied === "done"}>
                {applied === "done" ? "Payback updated" : "Use in payback"}
              </Button>
            </Needs>
            <Link className="text-sm text-ink underline-offset-2 hover:underline"
              href={`/lines/${encodeURIComponent(lineId)}/proposals#${run.proposal_id}`}>Open the proposal</Link>
            {applied !== "idle" && applied !== "busy" && applied !== "done" && <span className="text-danger">{applied}</span>}
          </div>
        )}
        <p className="border-t border-line pt-3 text-xs text-ink-faint">
          {res.summary} Seed {run.seed} · model {run.model_version} · {run.engine_version}. Same inputs, same numbers.
          {" "}{res.source}
        </p>
      </div>
    </Card>
  );
}
