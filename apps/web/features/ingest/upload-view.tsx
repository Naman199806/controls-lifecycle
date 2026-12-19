"use client";
import { useRef, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { saveResult } from "@/lib/store";
import { MOCK_RESULT } from "@/lib/mock";
import { API_CONFIGURED, ingestFile } from "@/lib/api";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import {
  Button, ButtonLink, Card, CardHeader, PageHeader, Stat, StatusPill, Table, Td, Th, cx,
} from "@/components/ui/primitives";
import { ingestIntoMachine, listMachineDevices } from "@/features/plants/api";
import type { Device, JobState, Machine } from "@/lib/types";
import {
  ACCEPT_ATTR, ACCEPTED_FORMATS, demoLifecycleOf, fileProblem, machineNameFromFile, SAMPLE_FILE_BODY, SAMPLE_FILE_NAME,
  summarize, type IngestSummary, type Lifecycle,
} from "./logic";
import { resolveMachine, TargetFields, useTargetPicker, type TargetChoice } from "./target-picker";
import { Notice, UploadIcon } from "./ui";
import { plainImportError } from "./hub-logic";
import { recordImport } from "./hub-store";
import { PartChip } from "@/components/parts/part-chip";

const INGEST_URL = process.env.NEXT_PUBLIC_INGEST_URL;
/** With a live API there is no per-device lifecycle lookup yet, so statuses are unknown. */
const lifecycleOf = (c: string): Lifecycle => (API_CONFIGURED ? "unknown" : demoLifecycleOf(c));
const RISK_ORDER: Lifecycle[] = ["discontinued", "end_of_life", "active_mature", "unknown", "active"];

export interface UploadOutcome {
  fileName: string;
  machine: Machine | null;
  devices: Device[];
  summary: IngestSummary;
  warnings: string[];
}

export function UploadView({ initialTarget, embedded = false, onImported, doneAction }: {
  initialTarget?: Partial<TargetChoice>;
  /** Inside another page (onboarding): no page header, no sample-data footer. */
  embedded?: boolean;
  onImported?: (o: UploadOutcome) => void;
  /** Replaces the "Open machine" button on the result card. */
  doneAction?: (o: UploadOutcome) => ReactNode;
}) {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const picker = useTargetPicker(initialTarget, { allowPreview: !embedded });
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [fileName, setFileName] = useState<string | null>(null);
  const [job, setJob] = useState<JobState | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [outcome, setOutcome] = useState<UploadOutcome | null>(null);

  async function handle(file: File | undefined) {
    if (!file || busy) return;
    setError(null);
    const problem = fileProblem(file);
    if (problem) { setError(problem); recordImport({ source: "plc", file: file.name, result: "failed", rowsIn: 0, rowsSkipped: 0, message: problem }); return; }
    setBusy(true); setJob(null); setOutcome(null); setFileName(file.name);
    try {
      const machine = await resolveMachine(picker.resolved, machineNameFromFile(file.name));
      let devices: Device[];
      let warnings: string[] = [];
      if (machine) {
        const r = await ingestIntoMachine(machine.id, file, { onState: setJob });
        warnings = r.warnings ?? [];
        devices = (await listMachineDevices(machine.id)).map((d) => d.device);
        picker.reloadMachines();
      } else {
        const r = await ingestFile(file, { onState: setJob });
        saveResult(r);
        devices = r.devices;
        warnings = r.warnings ?? [];
      }
      const o = { fileName: file.name, machine, devices, warnings, summary: summarize(devices, lifecycleOf) };
      setOutcome(o);
      recordImport({ source: "plc", file: file.name, result: "ok", rowsIn: devices.length, rowsSkipped: 0,
        message: warnings.length ? warnings.join(" ") : undefined,
        preview: { summary: `${devices.length} device${devices.length === 1 ? "" : "s"} found in ${file.name}.`,
          columns: [{ header: "Catalog number", field: "device" }], rows: devices.slice(0, 5).map((d) => ({ "Catalog number": d.catalog_number })) } });
      onImported?.(o);
    } catch (e) {
      setJob((j) => (j ? "failed" : j));
      const message = plainImportError(e);
      setError(message);
      recordImport({ source: "plc", file: file.name, result: "failed", rowsIn: 0, rowsSkipped: 0, message });
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  function trySample() {
    handle(new File([SAMPLE_FILE_BODY], SAMPLE_FILE_NAME, { type: "application/xml" }));
  }

  function reset() {
    setOutcome(null); setJob(null); setError(null); setFileName(null);
  }

  const targetReady = picker.ready;

  return (
    <div className={cx("space-y-4", !embedded && "mx-auto max-w-4xl")}>
      {!embedded && (
        <PageHeader
          title="Upload a PLC project file"
          description="Racklore reads the hardware tree from your controller export and lists every module with its lifecycle risk. Files are read, never written back."
        />
      )}

      {outcome ? (
        <ResultCard outcome={outcome} onAgain={reset} doneAction={doneAction} />
      ) : (
        <>
          <Card>
            <CardHeader title="1. Where do these devices belong?" subtitle="Pick the machine this controller runs. You can create a new one." />
            <div className="px-4 py-3"><TargetFields picker={picker} /></div>
          </Card>

          <Card>
            <CardHeader title="2. Add the file" />
            <div className="space-y-3 px-4 py-3">
              <div
                role="button"
                tabIndex={0}
                aria-label={busy ? `Reading ${fileName}… This usually takes a few seconds.` : "Drop a project file here or browse your computer"}
                aria-disabled={busy || !targetReady}
                onDragOver={(e) => { e.preventDefault(); if (!busy) setOver(true); }}
                onDragLeave={() => setOver(false)}
                onDrop={(e) => { e.preventDefault(); setOver(false); if (targetReady) handle(e.dataTransfer.files[0]); }}
                onClick={() => { if (!busy && targetReady) input.current?.click(); }}
                onKeyDown={(e) => { if ((e.key === "Enter" || e.key === " ") && !busy && targetReady) { e.preventDefault(); input.current?.click(); } }}
                className={cx(
                  "flex min-h-52 flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
                  over ? "border-accent bg-accent-soft" : "border-line-strong bg-surface-sunken",
                  busy || !targetReady ? "cursor-progress opacity-70" : "cursor-pointer hover:border-accent",
                )}
              >
                <span className="flex size-12 items-center justify-center rounded-full bg-surface text-ink-muted shadow-card"><UploadIcon /></span>
                <p className="text-base font-semibold text-ink">
                  {busy ? <>Reading <span className="font-mono text-sm">{fileName}</span>…</> : "Drop a project file here"}
                </p>{" "}
                <p className="text-sm text-ink-muted">{busy ? "This usually takes a few seconds." : <>or <span className="font-medium text-accent-strong underline underline-offset-2">browse your computer</span></>}</p>
              </div>
              <input ref={input} type="file" accept={ACCEPT_ATTR} className="hidden" aria-label="PLC project file" onChange={(e) => handle(e.target.files?.[0])} />

              <JobProgress state={job} />
              {error != null && <ErrorNotice error={error} />}

              <ul className="grid gap-2 sm:grid-cols-3" aria-label="Accepted formats">
                {ACCEPTED_FORMATS.map((f) => (
                  <li key={f.ext} className="rounded-md border border-line px-3 py-2">
                    <p className="text-sm font-semibold text-ink">{f.label} <span className="font-normal text-ink-faint">· {f.vendor}</span></p>
                    <p className="mt-0.5 text-xs text-ink-muted">{f.line}</p>
                  </li>
                ))}
              </ul>

              {!API_CONFIGURED && (
                <div className="flex flex-wrap items-center gap-3 border-t border-line pt-3">
                  <Button onClick={trySample} disabled={busy || !targetReady}>Try sample file</Button>
                  <span className="text-xs text-ink-muted">Runs the demo flow with a synthetic Rockwell Automation controller (Filler_Line3). Nothing leaves your browser.</span>
                </div>
              )}
            </div>
          </Card>

          {!embedded && (
            <p className="text-xs text-ink-faint">
              {INGEST_URL ? <>Files are sent to <code className="font-mono">{INGEST_URL}</code>.</>
                : <>Mock mode: no API is set, so uploads load the built-in sample controller.</>}
              {API_CONFIGURED && (
                <> <button type="button" className="font-medium text-accent-strong underline underline-offset-2"
                  onClick={() => { saveResult(MOCK_RESULT); router.push("/installed-base"); }}>Load sample data</button> into Installed base instead.</>
              )}
            </p>
          )}
        </>
      )}
    </div>
  );
}

function ResultCard({ outcome, onAgain, doneAction }: {
  outcome: UploadOutcome; onAgain: () => void; doneAction?: (o: UploadOutcome) => ReactNode;
}) {
  const { machine, devices, summary, warnings, fileName } = outcome;
  const rows = [...devices].sort((a, b) =>
    RISK_ORDER.indexOf(lifecycleOf(a.catalog_number)) - RISK_ORDER.indexOf(lifecycleOf(b.catalog_number)));
  const href = machine ? `/machines/${encodeURIComponent(machine.id)}` : "/installed-base";

  return (
    <Card>
      <CardHeader
        title="Import complete"
        subtitle={<><span className="font-mono">{fileName}</span>{machine ? <> → {machine.name}</> : " (preview only, not saved to a machine)"}</>}
      />
      <div className="space-y-4 px-4 py-3">
        <div className="grid grid-cols-3 gap-2 sm:gap-4">
          <Stat label="Devices found" value={summary.devices} />
          <Stat label="End of Life" value={summary.endOfLife} tone={summary.endOfLife ? "accent" : undefined} />
          <Stat label="Discontinued" value={summary.discontinued} tone={summary.discontinued ? "danger" : undefined} />
        </div>
        {API_CONFIGURED ? (
          <Notice tone="neutral">Lifecycle status is not known yet for {summary.unknown} of {summary.devices} devices. Open the machine to see its risk scores and spares coverage.</Notice>
        ) : (
          <Notice tone="neutral">Mock mode: lifecycle statuses below are demo data for the sample controller.</Notice>
        )}
        {warnings.length > 0 && (
          <Notice tone="info" title={`${warnings.length} parser warning${warnings.length > 1 ? "s" : ""}`}>
            <ul className="list-disc pl-5">{warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
          </Notice>
        )}

        {rows.length === 0 ? (
          <p className="rounded-lg border border-dashed border-line-strong px-4 py-6 text-center text-sm text-ink-muted">
            The file had no hardware modules. Check that the export includes the I/O configuration.
          </p>
        ) : (
          <>
            <ul className="space-y-2 md:hidden" aria-label="Devices by risk">
              {rows.map((d) => (
                <li key={d.name} className="rounded-md border border-line px-3 py-2">
                  <div className="flex items-center justify-between gap-2"><PartChip catalog={d.catalog_number} /><StatusPill status={lifecycleOf(d.catalog_number)} /></div>
                  <p className="mt-0.5 text-xs text-ink-muted">{d.name} · {d.vendor}</p>
                </li>
              ))}
            </ul>
            <div className="hidden md:block">
              <Table aria-label="Devices by risk">
                <thead><tr><Th>Status</Th><Th>Catalog number</Th><Th>Name</Th><Th>Vendor</Th><Th>Firmware</Th></tr></thead>
                <tbody>
                  {rows.map((d) => (
                    <tr key={d.name}>
                      <Td><StatusPill status={lifecycleOf(d.catalog_number)} /></Td>
                      <Td><PartChip catalog={d.catalog_number} /></Td>
                      <Td>{d.name}</Td>
                      <Td className="text-ink-muted">{d.vendor}</Td>
                      <Td className="font-mono text-sm tabular-nums text-ink-muted">{d.firmware ?? "—"}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </div>
          </>
        )}

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button onClick={onAgain} className="h-10">Upload another file</Button>
          {doneAction ? doneAction(outcome) : (
            <ButtonLink href={href} variant="primary" className="h-10">{machine ? "Open machine" : "Open installed base"}</ButtonLink>
          )}
        </div>
      </div>
    </Card>
  );
}
