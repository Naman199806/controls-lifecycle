"use client";
/**
 * Robot section for the machine page data panel (brief 74): controller, programs, I/O count and last alarms,
 * from uploaded FANUC / ABB exports and alarm logs. Read-only toward robots: files are read, nothing is sent back.
 */
import { useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import { Badge, Button, Card, CardHeader, CatalogNo, EmptyState, Skeleton } from "@/components/ui/primitives";
import { ingestIntoMachine } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import type { JobState, Machine, MachineIngestResult } from "@/lib/types";
import { getRobotSection } from "./api";
import {
  alarmSummary, controllerLabel, faultCount, fmtAlarmTime, isEmpty, kindLabel, orderPrograms, ROBOT_FILE_ACCEPT,
  severityLabel, severityTone,
} from "./logic";
import type { RobotAlarm, RobotController, RobotProgram, RobotSection as Section } from "./types";
import { useHandoff } from "@/features/add-files/use-handoff";

const PROGRAMS_SHOWN = 6;
const ALARMS_SHOWN = 5;

export function RobotSection({ machine, onImported }: { machine: Machine; onImported?: () => void }) {
  const load = useLoad(() => getRobotSection(machine), [machine.id]);
  const [job, setJob] = useState<JobState | null>(null);
  const [upload, setUpload] = useState<{ result?: MachineIngestResult; error?: unknown }>({});
  const fileInput = useRef<HTMLInputElement>(null);
  const busy = job === "queued" || job === "running";

  async function onFile(file: File) {
    setUpload({}); setJob(null);
    try {
      const result = await ingestIntoMachine(machine.id, file, { onState: setJob });
      setUpload({ result }); load.reload(); onImported?.();
    } catch (error) { setUpload({ error }); }
  }

  useHandoff("robot", (f) => void onFile(f));
  const pick = () => fileInput.current?.click();
  const section = load.data?.section ?? null;
  return (
    <Card data-testid="robot-section">
      <CardHeader title="Robot" subtitle="Programs, I/O and alarms from exported robot files. Read only."
        actions={<Button size="sm" disabled={busy} onClick={pick}>{busy ? "Importing…" : "Upload robot file"}</Button>} />
      <input ref={fileInput} type="file" className="sr-only" aria-label="Robot program, summary or alarm log"
        accept={ROBOT_FILE_ACCEPT} disabled={busy}
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void onFile(f); }} />
      <div className="space-y-4 px-4 py-3 text-sm">
        {(job || upload.result || upload.error != null) && (
          <div className="space-y-1">
            <JobProgress state={job} />
            {upload.result && (
              <p className="text-xs text-success">
                File read. {upload.result.devices_upserted} devices updated.
                {upload.result.warnings?.length ? ` ${upload.result.warnings.join("; ")}` : ""}
              </p>
            )}
            {upload.error != null && <ErrorNotice error={upload.error} />}
          </div>
        )}
        {load.error != null ? <ErrorNotice error={load.error} />
          : !section ? (
            <div role="status" className="space-y-2"><span className="sr-only">Loading robot data</span>
              <Skeleton className="h-5 w-48" /><Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-3/4" /></div>
          ) : isEmpty(section) ? (
            <EmptyState title="No robot files yet"
              body="Upload a FANUC .LS program or controller summary (.DG), an ABB RAPID module (.mod, .sys) or system summary (.xml), or an exported alarm log (.csv). Nothing is sent to the robot."
              action={<Button variant="primary" disabled={busy} onClick={pick}>Upload robot file</Button>} />
          ) : <RobotBody section={section} sample={!!load.data?.sample} />}
      </div>
    </Card>
  );
}

function RobotBody({ section, sample }: { section: Section; sample: boolean }) {
  const [allPrograms, setAllPrograms] = useState(false);
  const programs = orderPrograms(section.programs);
  const shown = allPrograms ? programs : programs.slice(0, PROGRAMS_SHOWN);
  const faults = faultCount(section);
  return (
    <>
      {sample && <p className="text-xs text-ink-faint">Sample data</p>}
      {section.controllers.length > 0 && (
        <ul className="space-y-1.5" aria-label="Controllers">
          {section.controllers.map((c, i) => <ControllerLine key={`${c.vendor}-${c.robot_name ?? i}`} c={c} />)}
        </ul>
      )}

      <dl className="grid grid-cols-3 gap-2 text-center">
        <Figure label="Programs" value={section.programs.length} />
        <Figure label="I/O signals" value={section.io_count} />
        <Figure label="Faults" value={faults} danger={faults > 0} hint={`${section.alarm_count} alarms`} />
      </dl>

      {programs.length > 0 && (
        <section aria-labelledby="robot-programs-h" className="space-y-1.5">
          <h3 id="robot-programs-h" className="text-xs font-medium text-ink-muted">Programs</h3>
          <ul className="divide-y divide-line rounded-md border border-line">
            {shown.map((p) => <ProgramRow key={`${p.vendor}-${p.module ?? ""}-${p.name}`} p={p} />)}
          </ul>
          {programs.length > PROGRAMS_SHOWN && (
            <Button size="sm" variant="ghost" onClick={() => setAllPrograms(!allPrograms)}>
              {allPrograms ? "Show fewer" : `Show all ${programs.length} programs`}
            </Button>
          )}
          {section.missing_routines.length > 0 && (
            <p className="text-xs text-ink-muted">
              Called but not uploaded: <span className="font-mono text-ink">{section.missing_routines.join(", ")}</span>
            </p>
          )}
        </section>
      )}

      <section aria-labelledby="robot-alarms-h" className="space-y-1.5">
        <h3 id="robot-alarms-h" className="text-xs font-medium text-ink-muted">
          Last alarms <span className="tracking-normal text-ink-faint">· {alarmSummary(section)}</span>
        </h3>
        {section.last_alarms.length === 0 ? (
          <p className="text-xs text-ink-muted">No alarm log uploaded. Export the robot&apos;s alarm history as CSV and upload it here.</p>
        ) : (
          <ul className="space-y-2">
            {section.last_alarms.slice(0, ALARMS_SHOWN).map((a) => <AlarmRow key={`${a.code}-${a.occurred_at}`} a={a} />)}
          </ul>
        )}
      </section>

      <p className="text-xs text-ink-faint">
        From {section.documents.length} file{section.documents.length === 1 ? "" : "s"}
        {section.documents[0]?.filename ? <> · latest <span className="font-mono">{section.documents[0].filename}</span></> : null}
      </p>
    </>
  );
}

function ControllerLine({ c }: { c: RobotController }) {
  return (
    <li className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
      <span className="font-medium text-ink">{controllerLabel(c)}</span>
      {c.robot_name && <span className="text-xs text-ink-muted">{c.robot_name}</span>}
      {c.robot_model && <span className="text-xs text-ink-muted">arm <CatalogNo>{c.robot_model}</CatalogNo></span>}
      {c.software_version && <span className="text-xs text-ink-muted">software <span className="font-mono text-ink">{c.software_version}</span></span>}
    </li>
  );
}

function Figure({ label, value, hint, danger }: { label: string; value: number; hint?: string; danger?: boolean }) {
  return (
    <div className="rounded-md bg-surface-sunken px-2 py-2">
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className={`text-lg font-semibold tabular-nums ${danger ? "text-danger" : "text-ink"}`}>{value}</dd>
      {hint && <dd className="text-xs text-ink-faint tabular-nums">{hint}</dd>}
    </div>
  );
}

function ProgramRow({ p }: { p: RobotProgram }) {
  const facts = [
    p.vendor,
    p.module ? `module ${p.module}` : null,
    p.calls.length ? `calls ${p.calls.length}` : null,
    `I/O ${p.io_count}`,
    `${p.motion_count} moves`,
  ].filter(Boolean).join(" · ");
  return (
    <li className="space-y-0.5 px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-sm text-ink">{p.name}</span>
        <Badge>{kindLabel(p.kind)}</Badge>
      </div>
      {p.comment && <p className="text-xs text-ink-muted">{p.comment}</p>}
      <p className="text-xs text-ink-faint tabular-nums">{facts}</p>
    </li>
  );
}

function AlarmRow({ a }: { a: RobotAlarm }) {
  return (
    <li className="space-y-0.5">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={severityTone(a.severity)}>{severityLabel(a.severity)}</Badge>
        <span className="font-mono text-sm text-ink">{a.code}</span>
        <span className="text-xs text-ink-faint tabular-nums">{fmtAlarmTime(a.occurred_at)}</span>
      </div>
      {a.text && <p className="text-xs text-ink-muted">{a.text}</p>}
    </li>
  );
}
