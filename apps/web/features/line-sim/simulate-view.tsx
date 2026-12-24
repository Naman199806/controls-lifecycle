"use client";
import { useState } from "react";
import { Badge, Button, Card, EmptyState } from "@/components/ui/primitives";
import { buildLineModel, calibrateLineModel, saveLineModel, simulate } from "./api";
import { CALIBRATION_LABEL, calibrationTone, headline, runTitle } from "./logic";
import { ratioText } from "@/features/metric-source/format";
import { ModelEditor } from "./model-editor";
import { ResultPanel } from "./result-panel";
import type { LineModelOut, SimRun, SimulateRequest } from "./types";
import { WhatIfForm, type ProposalOption } from "./what-if-form";
import { Needs } from "@/features/write-access/needs";

const msg = (e: unknown) => (e instanceof Error ? e.message : "The simulation did not finish. Try again.");

function CalibrationStrip({ m, busy, onCalibrate, onRebuild }: { m: LineModelOut; busy: boolean;
  onCalibrate: () => void; onRebuild: () => void }) {
  const status = m.calibration_status;
  return (
    <Card className="px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={calibrationTone(status)}>{CALIBRATION_LABEL[status ?? "unchecked"]}</Badge>
            <span className="text-xs text-ink-muted tabular-nums">
              {m.saved ? `Model v${m.version}` : "Draft from data, not saved"} · {m.model_version} · {m.engine_version}
            </span>
          </div>
          <p className="text-sm text-ink">
            {m.calibration?.message ?? (m.model.actual
              ? `Check the model against the line's actual OEE (${ratioText(m.model.actual.oee)}) before trusting what-ifs.`
              : "No production counts yet: import them on the KPIs tab to check the model against the actual OEE.")}
          </p>
        </div>
        <Needs action="plant_settings.lines">
        <div className="flex gap-2">
          <Button size="sm" onClick={onRebuild} disabled={busy}>{m.saved ? "Rebuild from data" : "Save from data"}</Button>
          <Button size="sm" variant="primary" onClick={onCalibrate} disabled={busy || !m.saved}>Check calibration</Button>
        </div>
        </Needs>
      </div>
    </Card>
  );
}

function RunList({ runs, selected, onSelect }: { runs: SimRun[]; selected: string | null; onSelect: (id: string) => void }) {
  if (!runs.length) return null;
  return (
    <Card>
      <div className="border-b border-line px-4 py-2 text-sm font-semibold text-ink">Runs on this line</div>
      <ul className="divide-y divide-line">
        {runs.map((r) => (
          <li key={r.id}>
            <button type="button" onClick={() => r.result && onSelect(r.id)} disabled={!r.result} aria-pressed={selected === r.id}
              className={`flex w-full flex-col items-start gap-0.5 px-4 py-2 text-left text-sm disabled:cursor-default ${selected === r.id ? "bg-accent-soft" : "hover:bg-surface-sunken"}`}>
              <span className="font-medium text-ink">{runTitle(r)}</span>
              <span className="text-xs text-ink-muted tabular-nums">
                {headline(r) ?? r.summary?.split(". ")[0]} · seed {r.seed} · {new Date(r.created_at).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" })} UTC
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** The simulate tab of a line: calibration, what-if, result, history and the editable model. */
export function SimulateView({ lineId, initial, runs: initialRuns, proposals, initialProposal }: {
  lineId: string; initial: LineModelOut; runs: SimRun[]; proposals: ProposalOption[]; initialProposal: string | null;
}) {
  const [m, setM] = useState(initial);
  const [runs, setRuns] = useState(initialRuns);
  const pick = (rs: SimRun[]) => (initialProposal && rs.find((r) => r.proposal_id === initialProposal && r.result))
    || rs.find((r) => r.result) || null;
  const [selected, setSelected] = useState<string | null>(() => pick(initialRuns)?.id ?? null);
  const [busy, setBusy] = useState<"" | "model" | "run">("");
  const [modelError, setModelError] = useState<string | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const current = runs.find((r) => r.id === selected) ?? null;

  if (!m.model.stations.length) {
    return <EmptyState title="No machines on this line" body="Add the line's machines in order to simulate it." />;
  }
  const guard = async (kind: "model" | "run", fn: () => Promise<void>) => {
    setBusy(kind);
    (kind === "model" ? setModelError : setRunError)(null);
    try { await fn(); } catch (e) { (kind === "model" ? setModelError : setRunError)(msg(e)); } finally { setBusy(""); }
  };
  const run = (req: SimulateRequest) => guard("run", async () => {
    const r = await simulate(lineId, req);
    setRuns((rs) => [r, ...rs.filter((x) => x.id !== r.id)]);
    setSelected(r.id);
  });
  return (
    <div className="space-y-4">
      <CalibrationStrip m={m} busy={busy !== ""}
        onRebuild={() => guard("model", async () => setM(await buildLineModel(lineId, 30, m.saved ? m.version : null)))}
        onCalibrate={() => guard("model", async () => setM((await calibrateLineModel(lineId)).model))} />
      {modelError && <p className="text-sm text-danger">{modelError}</p>}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[400px_minmax(0,1fr)]">
        <div className="min-w-0 space-y-4">
          <WhatIfForm model={m.model} proposals={proposals} initialProposal={initialProposal} busy={busy === "run"}
            error={runError} onRun={run} />
          <RunList runs={runs} selected={selected} onSelect={setSelected} />
        </div>
        <div className="min-w-0">
          {current ? <ResultPanel key={current.id} run={current} model={m.model} lineId={lineId} />
            : <EmptyState title="No what-if yet" body="Pick a proposal or add a change, then run the simulation. The result shows OEE before and after, with P10 to P90 ranges, and which machine limits the line." />}
        </div>
      </div>
      <ModelEditor key={`${m.model_version}-${m.version}`} model={m.model} saving={busy === "model"} error={modelError}
        onSave={(model) => guard("model", async () => setM(await saveLineModel(lineId, model, m.saved ? m.version : null)))} />
    </div>
  );
}
