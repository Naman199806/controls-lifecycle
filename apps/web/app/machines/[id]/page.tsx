"use client";
import { useParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import { Empty, Loading } from "@/components/ui/states";
import { getLine, getMachine, getPlant, ingestIntoMachine, listMachineDevices, machineCoverage } from "@/features/plants/api";
import { summarizeCoverage } from "@/features/plants/coverage";
import type { MachineIngestResult } from "@/lib/types";
import { useLoad } from "@/features/plants/use-load";
import { SparesCell } from "@/features/storeroom/spares-cell";
import { ReplacementCheck } from "@/features/verdict/replacement-check";
import { BandBadge, RiskSummary } from "@/features/risk/risk-summary";
import { sortByRisk } from "@/features/risk/mock-risk";
import { scoreRisk } from "@/lib/api/services";
import type { JobState, RiskScore } from "@/lib/types";

function MachinePageInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const machine = await getMachine(id);
    const line = await getLine(machine.line_id);
    return { machine, line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const devices = useLoad(() => listMachineDevices(id), [id]);
  const coverage = useLoad(() => machineCoverage(id), [id]);
  const [selected, setSelected] = useState<string | null>(null);
  const [job, setJob] = useState<JobState | null>(null);
  const [upload, setUpload] = useState<{ result?: MachineIngestResult; error?: unknown }>({});

  const byCatalog = useMemo(() => new Map((coverage.data ?? []).map((m) => [m.catalog_number, m])), [coverage.data]);
  const [riskSort, setRiskSort] = useState<"asc" | "desc" | null>(null);
  const crit = ctx.data?.machine.criticality ?? 3;
  const downtime = ctx.data?.machine.downtime_cost_per_hour ?? null;
  const risk = useLoad(async () => {
    if (!devices.data || !coverage.data || !ctx.data) return null;
    if (devices.data.length === 0) return null;
    return scoreRisk({
      items: devices.data.map((d) => ({
        device: d.device,
        criticality: crit,
        ...(downtime != null ? { downtime_cost_per_hour: downtime } : {}),
        ...(byCatalog.get(d.device.catalog_number) ? { match: { match_type: byCatalog.get(d.device.catalog_number)!.match_type, qty_available: byCatalog.get(d.device.catalog_number)!.qty_available } } : {}),
      })),
    });
  }, [devices.data, coverage.data, ctx.data, byCatalog, crit, downtime]);
  const scoreOf = useMemo(() => {
    const m = new Map<string, RiskScore>();
    risk.data?.scores.forEach((s, i) => { const d = devices.data?.[i]; if (d) m.set(d.id, s); });
    return m;
  }, [risk.data, devices.data]);
  const rows = useMemo(() => {
    const list = devices.data ?? [];
    return riskSort ? sortByRisk(list, (d) => scoreOf.get(d.id)?.score, riskSort) : list;
  }, [devices.data, scoreOf, riskSort]);
  const controllerFw = devices.data?.find((d) => d.device.is_controller)?.device.firmware ?? null;

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <Loading />;
  const { machine, line, plant } = ctx.data;
  const sum = coverage.data ? summarizeCoverage(coverage.data) : null;
  const sel = devices.data?.find((d) => d.id === selected) ?? null;

  async function onFile(file: File) {
    setUpload({}); setJob(null);
    try {
      const result = await ingestIntoMachine(id, file, { onState: setJob });
      setUpload({ result }); devices.reload(); coverage.reload();
    } catch (error) { setUpload({ error }); }
  }

  return (
    <div className="space-y-4">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: machine.name },
      ]} />
      <div>
        <h1 className="text-lg font-semibold">{machine.name}</h1>
        <p className="text-slate-600">{machine.criticality != null ? `Criticality ${machine.criticality}` : "Criticality not set"}{machine.downtime_cost_per_hour != null ? ` · downtime $${machine.downtime_cost_per_hour.toLocaleString("en-US")}/h` : ""}</p>
      </div>

      <section className="space-y-2 border border-slate-300 bg-white p-3">
        <h2 className="font-semibold">Upload PLC project</h2>
        <p className="text-slate-600">L5X, AML or CSV export. The file is read only; nothing is written back to the PLC.</p>
        <input type="file" accept=".l5x,.aml,.xml,.csv" disabled={job === "queued" || job === "running"}
          onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void onFile(f); }} />
        <JobProgress state={job} />
        {upload.result && <p className="text-emerald-800">{upload.result.devices_upserted} devices updated.{upload.result.warnings?.length ? ` ${upload.result.warnings.length} warning(s): ${upload.result.warnings.join("; ")}` : ""}</p>}
        {upload.error != null && <ErrorNotice error={upload.error} />}
      </section>

      <section className="space-y-2">
        <h2 className="font-semibold">Spare coverage</h2>
        {coverage.error != null ? <ErrorNotice error={coverage.error} /> : !sum ? <Loading /> : sum.total === 0 ? (
          <Empty>No coverage yet. Upload a PLC project above and import storeroom stock to see which devices have spares.</Empty>
        ) : (
          <p><strong>{sum.coveredPct}%</strong> of {sum.total} devices have an exact spare · {sum.series_mismatch} series mismatch · {sum.no_spare} with no spare</p>
        )}
      </section>

      <section className="space-y-2 border border-slate-300 bg-slate-50 p-3">
        <h2 className="font-semibold">Risk</h2>
        {risk.error != null ? <ErrorNotice error={risk.error} /> : devices.data?.length === 0 ? (
          <Empty>No devices to score yet.</Empty>
        ) : !risk.data ? <Loading /> : <RiskSummary machine={risk.data.machine} scores={risk.data.scores} />}
      </section>

      <div className="grid items-start gap-4 lg:grid-cols-[2fr_1fr]">
        <section className="space-y-2">
          <h2 className="font-semibold">Devices</h2>
          {devices.error != null ? <ErrorNotice error={devices.error} /> : !devices.data ? <Loading /> : devices.data.length === 0 ? (
            <Empty>No devices yet. Upload this machine&apos;s PLC project above to list its hardware.</Empty>
          ) : (
            <table className="w-full border border-slate-300 bg-white">
              <thead className="bg-slate-100 text-left"><tr><th className="px-2 py-1">Name</th><th className="px-2 py-1">Catalog #</th><th className="px-2 py-1">Vendor</th><th className="px-2 py-1">FW</th><th className="px-2 py-1">Slot</th><th className="px-2 py-1">Spares</th><th className="px-2 py-1" aria-sort={riskSort === "asc" ? "ascending" : riskSort === "desc" ? "descending" : "none"}><button type="button" className="font-semibold underline decoration-dotted" onClick={() => setRiskSort(riskSort === "desc" ? "asc" : "desc")}>Risk{riskSort === "desc" ? " ▼" : riskSort === "asc" ? " ▲" : ""}</button></th></tr></thead>
              <tbody>
                {rows.map((d) => (
                  <tr key={d.id} onClick={() => setSelected(d.id)} aria-selected={d.id === selected}
                    className={`cursor-pointer border-t border-slate-200 ${d.id === selected ? "bg-sky-50" : "hover:bg-slate-50"}`}>
                    <td className="px-2 py-1">{d.device.name}</td>
                    <td className="px-2 py-1 font-mono">{d.device.catalog_number}</td>
                    <td className="px-2 py-1">{d.device.vendor}</td>
                    <td className="px-2 py-1">{d.device.firmware ?? "—"}</td>
                    <td className="px-2 py-1">{d.device.slot ?? "—"}</td>
                    <td className="px-2 py-1"><SparesCell m={byCatalog.get(d.device.catalog_number)} /></td>
                    <td className="px-2 py-1">{scoreOf.get(d.id) ? <BandBadge band={scoreOf.get(d.id)!.band} score={scoreOf.get(d.id)!.score} /> : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
        <aside className="space-y-2">
          <h2 className="font-semibold">Replacement check</h2>
          {sel ? <ReplacementCheck key={sel.id} device={sel.device} controllerFirmware={controllerFw} />
            : <Empty>Select a device to check a replacement part against it.</Empty>}
        </aside>
      </div>
    </div>
  );
}

export default function MachinePage() {
  return <Suspense fallback={<Loading />}><MachinePageInner /></Suspense>;
}
