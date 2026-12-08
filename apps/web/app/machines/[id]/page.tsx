"use client";
import { useParams } from "next/navigation";
import { Suspense, useMemo, useRef, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import { Button, Card, CardHeader, EmptyState, PageHeader, Stat } from "@/components/ui/primitives";
import { getLine, getMachine, getPlant, ingestIntoMachine, listMachineDevices, machineCoverage } from "@/features/plants/api";
import { summarizeCoverage } from "@/features/plants/coverage";
import { LifecycleSourceNote } from "@/features/risk/lifecycle-source";
import { CategoryLabel } from "@/features/plants/category-icon";
import { categoryOf } from "@/features/plants/equipment";
import Link from "next/link";
import { ExportReportButton } from "@/features/reports/export-report-button";
import { DeviceFilters } from "@/features/plants/device-filters";
import { buildRows, filterRows, importInfo, NO_FILTER, rowStats, sortRows, vendorsOf, type RowFilter } from "@/features/plants/device-rows";
import { DeviceTable } from "@/features/plants/device-table";
import { DEMO_LIFECYCLE } from "@/features/risk/lifecycle-source";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { lifecycleOf } from "@/features/risk/lifecycle";
import { RiskSummary } from "@/features/risk/risk-summary";
import { MachineRiskCard, MachineRiskInline } from "@/features/risk/machine-risk-card";
import { getOwnRisk, refreshOwnRisk, type OwnRisk } from "@/features/risk/machine-risk-api";
import { ReplacementCheck } from "@/features/verdict/replacement-check";
import { RobotSection } from "@/features/robots/robot-section";
import { scoreRisk } from "@/lib/api/services";
import type { JobState, MachineIngestResult, RiskScore } from "@/lib/types";

function fmtTime(iso: string | null): string {
  if (!iso) return "never";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}

function MachinePageInner() {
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

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={8} label="Loading machine" />;
  const { machine, line, plant } = ctx.data;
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

  const meta = [
    machine.criticality != null ? `Criticality ${machine.criticality}` : "Criticality not set",
    machine.downtime_cost_per_hour != null ? `downtime $${machine.downtime_cost_per_hour.toLocaleString("en-US")}/h` : null,
  ].filter(Boolean).join(" · ");

  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: machine.name },
      ]} />
      <PageHeader
        title={machine.name}
        eyebrow={<span className="flex flex-wrap items-center gap-2"><CategoryLabel category={categoryOf(machine)} /><span>{line.name} · {plant.name}</span><span aria-hidden>·</span><Link className="underline underline-offset-2 hover:text-ink" href={`/machines/${encodeURIComponent(machine.id)}/manuals`}>Manuals</Link><span aria-hidden>·</span><Link className="underline underline-offset-2 hover:text-ink" href={`/machines/${encodeURIComponent(machine.id)}/troubleshoot`}>Troubleshoot</Link><span aria-hidden>·</span><Link className="underline underline-offset-2 hover:text-ink" href={`/machines/${encodeURIComponent(machine.id)}/process`}>Process</Link><span aria-hidden>·</span><Link className="underline underline-offset-2 hover:text-ink" href={`/lines/${encodeURIComponent(line.id)}/proposals`}>Improvements</Link><span aria-hidden>·</span><Link className="underline underline-offset-2 hover:text-ink" href={`/machines/${encodeURIComponent(machine.id)}/retrofit`}>Retrofit</Link><span aria-hidden>·</span><Link className="underline underline-offset-2 hover:text-ink" href={`/cad?machine=${encodeURIComponent(machine.id)}`}>Parts</Link></span>}
        description={
          <span className="flex flex-col gap-0.5">
            <span>{meta}</span>
            <MachineRiskInline risk={ownFresh.risk ?? ownLoad.data} />
            <span className="text-xs">
              Source files: {info.sources.length ? <span className="font-mono">{info.sources.join(", ")}</span> : "none yet"}
              {" · "}Last import: <span className="tabular-nums">{fmtTime(info.lastImport)}</span>
            </span>
          </span>
        }
        actions={<>
          <LifecycleSourceNote />
          <input ref={fileInput} type="file" className="sr-only" aria-label="PLC project file" accept=".l5x,.aml,.xml,.csv" disabled={busy}
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void onFile(f); }} />
          <Button variant="primary" className="h-10" disabled={busy} onClick={() => fileInput.current?.click()}>
            {busy ? "Importing…" : "Upload PLC project"}
          </Button>
          <ExportReportButton scope="machine" id={machine.id} plantId={plant.id} />
        </>}
      />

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

        {devices.data && (
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat label="Devices" value={stats.devices} />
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

          <aside className="grid items-start gap-4 lg:grid-cols-3 2xl:grid-cols-1">
            <div id="risk" className="scroll-mt-4">
              <MachineRiskCard machine={machine} risk={ownFresh.risk ?? ownLoad.data ?? null}
                error={ownFresh.error ?? ownLoad.error ?? null} loading={!ownLoad.data && ownLoad.error == null && !ownFresh.risk}
                refreshing={ownFresh.busy} onRefresh={() => void refreshOwn()} />
            </div>
            <RobotSection machine={machine} onImported={() => { devices.reload(); coverage.reload(); }} />
            <Card id="replacement-check" className="scroll-mt-4">
              <CardHeader title="Replacement check" subtitle="Rule verdict for a part against the selected device." />
              <div className="px-4 py-3">
                {sel ? <ReplacementCheck key={sel.id} device={sel.device} controllerFirmware={controllerFw} />
                  : <p className="text-sm text-ink-muted">Select a device in the table to check a replacement part against it.</p>}
              </div>
            </Card>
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
          </aside>
        </div>
      </div>
    </div>
  );
}

export default function MachinePage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><MachinePageInner /></Suspense>;
}
