"use client";
/**
 * Machine › Parts and documents › PLC program (brief 143; this was the machine overview before). The devices in
 * the machine's PLC program with lifecycle, spares and risk, the replacement check (a rule verdict with its
 * source), robots and other sub-assemblies, and the PLC project upload. The file is read only; nothing is written
 * back to the PLC.
 */
import { useParams } from "next/navigation";
import { useEffect, Suspense, useMemo, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import { Button, Card, CardHeader, EmptyState, Stat } from "@/components/ui/primitives";
import { Answer, Details, PageQuestion } from "@/components/ui/page-parts";
import { getLine, getMachine, getPlant, ingestIntoMachine, listMachineDevices, machineCoverage } from "@/features/plants/api";
import { summarizeCoverage } from "@/features/plants/coverage";
import { LifecycleSourceNote } from "@/features/risk/lifecycle-source";
import { Menu } from "@/components/ui/menu";
import { reportPagePath } from "@/features/reports/report-url";
import { DeviceFilters } from "@/features/plants/device-filters";
import { buildRows, filterRows, importInfo, NO_FILTER, rowStats, sortRows, vendorsOf, type RowFilter } from "@/features/plants/device-rows";
import { DeviceTable } from "@/features/plants/device-table";
import { DEMO_LIFECYCLE } from "@/features/risk/lifecycle-source";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { lifecycleOf } from "@/features/risk/lifecycle";
import { RiskSummary } from "@/features/risk/risk-summary";
import { MachineRiskCard } from "@/features/risk/machine-risk-card";
import { getOwnRisk, refreshOwnRisk, type OwnRisk } from "@/features/risk/machine-risk-api";
import { ReplacementCheck } from "@/features/verdict/replacement-check";
import { RobotSection } from "@/features/robots/robot-section";
import { MachineTabs } from "@/features/machines/machine-tabs";
import { scoreRisk } from "@/lib/api/services";
import type { JobState, MachineIngestResult, RiskScore } from "@/lib/types";
import { peek } from "@/features/add-files/handoff";
import { useHandoff } from "@/features/add-files/use-handoff";

function fmtTime(iso: string | null): string {
  if (!iso) return "never";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}

function ProgramPageInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const machine = await getMachine(id);
    const line = await getLine(machine.line_id);
    return { machine, line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const devices = useLoad(() => listMachineDevices(id), [id]);
  const coverage = useLoad(() => machineCoverage(id), [id]);
  const ownLoad = useLoad(async () => (ctx.data ? getOwnRisk(ctx.data.machine) : null), [ctx.data]);
  const [ownFresh, setOwnFresh] = useState<{ risk?: OwnRisk; error?: unknown; busy: boolean }>({ busy: false });
  const [selected, setSelected] = useState<string | null>(null);
  const [job, setJob] = useState<JobState | null>(null);
  const [upload, setUpload] = useState<{ result?: MachineIngestResult; error?: unknown }>({});
  const [filter, setFilter] = useState<RowFilter>(NO_FILTER);
  const [riskSort, setRiskSort] = useState<"asc" | "desc" | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const byCatalog = useMemo(() => new Map((coverage.data ?? []).map((m) => [m.catalog_number, m])), [coverage.data]);
  const crit = ctx.data?.machine.criticality ?? 3;
  const downtime = ctx.data?.machine.downtime_cost_per_hour ?? null;
  const risk = useLoad(async () => {
    if (!devices.data || !coverage.data || !ctx.data) return null;
    if (devices.data.length === 0) return null;
    return scoreRisk({
      items: devices.data.map((d) => {
        const status = lifecycleOf(d.device.catalog_number, DEMO_LIFECYCLE).status;
        const m = byCatalog.get(d.device.catalog_number);
        return {
          device: d.device,
          criticality: crit,
          ...(downtime != null ? { downtime_cost_per_hour: downtime } : {}),
          ...(status !== "unknown" ? { lifecycle_status: status } : {}),
          ...(m ? { match: { match_type: m.match_type, qty_available: m.qty_available } } : {}),
        };
      }),
    });
  }, [devices.data, coverage.data, ctx.data, byCatalog, crit, downtime]);
  const scoreOf = useMemo(() => {
    const m = new Map<string, RiskScore>();
    risk.data?.scores.forEach((s, i) => { const d = devices.data?.[i]; if (d) m.set(d.id, s); });
    return m;
  }, [risk.data, devices.data]);
  const allRows = useMemo(() => buildRows(devices.data ?? [], {
    demoLifecycle: DEMO_LIFECYCLE, matchOf: (c) => byCatalog.get(c), scoreOf: (i) => scoreOf.get(i),
  }), [devices.data, byCatalog, scoreOf]);
  const rows = useMemo(() => sortRows(filterRows(allRows, filter), riskSort), [allRows, filter, riskSort]);
  const controllerFw = devices.data?.find((d) => d.device.is_controller)?.device.firmware ?? null;

  useHandoff("plc", (f) => void onFile(f), ctx.data != null);
  // A robot file handed over from "Add your files" is read inside the section below: show it.
  const [robotHanded, setRobotHanded] = useState(false);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- once per showing, from outside React
  useEffect(() => { if (peek("robot")) setRobotHanded(true); }, []);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={8} label="Loading machine" />;
  const { machine, line } = ctx.data;
  const sum = coverage.data ? summarizeCoverage(coverage.data) : null;
  const sel = devices.data?.find((d) => d.id === selected) ?? null;
  const stats = rowStats(allRows);
  const info = importInfo(devices.data ?? []);
  const busy = job === "queued" || job === "running";

  function selectDevice(deviceId: string) {
    setSelected(deviceId);
    requestAnimationFrame(() => document.getElementById("replacement-check")?.scrollIntoView({ behavior: "smooth", block: "nearest" }));
  }

  async function refreshOwn() {
    setOwnFresh({ busy: true });
    try { setOwnFresh({ risk: await refreshOwnRisk(machine), busy: false }); }
    catch (error) { setOwnFresh({ error, busy: false }); }
  }

  async function onFile(file: File) {
    setUpload({}); setJob(null);
    try {
      const result = await ingestIntoMachine(id, file, { onState: setJob });
      setUpload({ result }); devices.reload(); coverage.reload();
    } catch (error) { setUpload({ error }); }
  }


  return (
    <div className="mx-auto max-w-[1400px]">
      <PageQuestion context={<>{line.name} › {machine.name}</>} question="What is in this machine's PLC program?"
        note={<>Source files: {info.sources.length ? <span className="font-mono">{info.sources.join(", ")}</span> : "none yet"} · Last import: <span className="tabular-nums">{fmtTime(info.lastImport)}</span></>}
        action={<>
          <input ref={fileInput} type="file" className="sr-only" aria-label="PLC project file" accept=".l5x,.aml,.xml,.csv" disabled={busy}
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void onFile(f); }} />
          <Button variant="primary" className="h-10" disabled={busy} onClick={() => fileInput.current?.click()}>{busy ? "Importing…" : "Upload PLC project"}</Button>
        </>}
        secondary={<>
          <LifecycleSourceNote />
          <Menu label="More actions" align="end" buttonLabel={<span className="text-sm">More actions</span>}
            buttonClassName="h-10 border border-line bg-surface px-3 font-medium text-ink shadow-card hover:border-line-strong"
            items={[
              { label: "Export report", href: reportPagePath("machine", machine.id) },
              { label: "Get quotes", href: `/sourcing/new?machine=${encodeURIComponent(machine.id)}&line=${encodeURIComponent(line.id)}` },
            ]} />
        </>} />
      <MachineTabs machineId={machine.id} lineId={machine.line_id} />

      <div className="space-y-6">
        {(job || upload.result || upload.error != null) && (
          <Card className="space-y-2 px-4 py-3">
            <p className="text-xs text-ink-muted">L5X, AML or CSV export. The file is read only; nothing is written back to the PLC.</p>
            <JobProgress state={job} />
            {upload.result && (
              <p className="text-sm text-success">
                {upload.result.devices_upserted} devices updated.
                {upload.result.warnings?.length ? ` ${upload.result.warnings.length} warning(s): ${upload.result.warnings.join("; ")}` : ""}
              </p>
            )}
            {upload.error != null && <ErrorNotice error={upload.error} />}
          </Card>
        )}

        {devices.data && devices.data.length > 0 && (
          <Answer tone={stats.discontinued || stats.noSpare ? "bad" : "neutral"}>
            {stats.devices} devices · {stats.discontinued + stats.eol} end of life or discontinued{sum ? ` · ${stats.noSpare} with no spare on the shelf` : ""}.
          </Answer>
        )}
        {devices.data && devices.data.length > 0 && (
          <div className="grid grid-cols-3 gap-3">
            <Stat label="End of Life" value={stats.eol} tone={stats.eol ? "accent" : undefined} />
            <Stat label="Discontinued" value={stats.discontinued} tone={stats.discontinued ? "danger" : undefined} />
            <Stat label="No spare" value={sum ? stats.noSpare : "—"} tone={stats.noSpare ? "danger" : undefined}
              hint={sum ? `${sum.coveredPct}% have an exact spare` : coverage.error != null ? "Coverage unavailable" : "Matching spares…"} />
          </div>
        )}

        <div className="grid items-start gap-4 2xl:grid-cols-[minmax(0,1fr)_22rem]">
          <section className="min-w-0 space-y-3" aria-labelledby="devices-h">
            <h2 id="devices-h" className="text-sm font-semibold text-ink">Devices <span className="font-normal text-ink-muted">· worst status first</span></h2>
            {devices.error != null ? <ErrorNotice error={devices.error} /> : !devices.data ? <SkeletonRows rows={6} label="Loading devices" /> : devices.data.length === 0 ? (
              <EmptyState title="No devices yet" body="Upload this machine's PLC project to list its hardware. The file is read only."
                action={<Button variant="primary" disabled={busy} onClick={() => fileInput.current?.click()}>Upload PLC project</Button>} />
            ) : (
              <>
                <DeviceFilters value={filter} onChange={setFilter} vendors={vendorsOf(allRows)} shown={rows.length} total={allRows.length} />
                {coverage.error != null && <ErrorNotice error={coverage.error} />}
                <DeviceTable rows={rows} total={allRows.length} selected={selected} onSelect={selectDevice}
                  scoreSort={riskSort} onScoreSort={() => setRiskSort(riskSort === "desc" ? "asc" : "desc")} onClear={() => setFilter(NO_FILTER)} />
              </>
            )}
          </section>

          <aside className="grid items-start gap-4 lg:grid-cols-2 2xl:grid-cols-1">
            <div id="risk" className="scroll-mt-4">
              <MachineRiskCard machine={machine} risk={ownFresh.risk ?? ownLoad.data ?? null}
                error={ownFresh.error ?? ownLoad.error ?? null} loading={!ownLoad.data && ownLoad.error == null && !ownFresh.risk}
                refreshing={ownFresh.busy} onRefresh={() => void refreshOwn()} />
            </div>
            <Card id="replacement-check" className="scroll-mt-4">
              <CardHeader title="Replacement check" subtitle="Rule verdict for a part against the selected device." />
              <div className="px-4 py-3">
                {sel ? <ReplacementCheck key={sel.id} device={sel.device} controllerFirmware={controllerFw} />
                  : <p className="text-sm text-ink-muted">Select a device in the table to check a replacement part against it.</p>}
              </div>
            </Card>
          </aside>
        </div>

        {/* With no parts yet, the robot upload in here is the other way in: a robot has no PLC project. */}
        <Details summary="Risk, spare coverage and sub-assemblies" hint="device risk scores, spare coverage, robots on this machine"
          open={devices.data?.length === 0 || robotHanded || undefined}>
          <div className="grid items-start gap-4 lg:grid-cols-2">
              <Card>
                <CardHeader title="Risk" />
                <div className="px-4 py-3">
                  {risk.error != null ? <ErrorNotice error={risk.error} /> : devices.data?.length === 0 ? (
                    <p className="text-sm text-ink-muted">No devices to score yet.</p>
                  ) : !risk.data ? <SkeletonRows rows={3} label="Scoring risk" /> : <RiskSummary machine={risk.data.machine} scores={risk.data.scores} />}
                </div>
              </Card>
              <Card>
                <CardHeader title="Spare coverage" />
                <div className="px-4 py-3 text-sm">
                  {coverage.error != null ? <ErrorNotice error={coverage.error} /> : !sum ? <SkeletonRows rows={1} /> : sum.total === 0 ? (
                    <p className="text-ink-muted">No coverage yet. Upload a PLC project and import storeroom stock to see which devices have spares.</p>
                  ) : (
                    <p className="text-ink tabular-nums">
                      <strong>{sum.coveredPct}%</strong> of {sum.total} devices have an exact spare · {sum.series_mismatch} series mismatch · {sum.no_spare} with no spare
                    </p>
                  )}
                </div>
              </Card>
          </div>
          <RobotSection machine={machine} onImported={() => { devices.reload(); coverage.reload(); }} />
        </Details>
      </div>
    </div>
  );
}

export default function MachineProgramPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><ProgramPageInner /></Suspense>;
}
