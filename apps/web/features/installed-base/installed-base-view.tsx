"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useResult } from "@/lib/store";
import { API_CONFIGURED } from "@/lib/api";
import { Copilot } from "@/features/copilot/copilot";
import { useStoreroom } from "@/features/storeroom/use-storeroom";
import { SparesCell } from "@/features/storeroom/spares-cell";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Loading } from "@/components/ui/states";
import { devicesToCsv } from "@/lib/csv";
import type { Device } from "@/lib/types";
import { groupByMachine, type MachineGroup } from "./group-by-machine";

type Key = "name" | "catalog_number" | "series" | "firmware" | "slot" | "address" | "inhibited";
const HEADERS: [Key, string][] = [
  ["name", "Name"], ["catalog_number", "Catalog #"], ["series", "Series"], ["firmware", "Firmware"],
  ["slot", "Slot"], ["address", "Address"], ["inhibited", "Inhibited"],
];

function cmp(a: Device, b: Device, k: Key): number {
  const x = a[k], y = b[k];
  if (x == null && y == null) return 0;
  if (x == null) return 1; // blanks last
  if (y == null) return -1;
  return typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
}

export function InstalledBaseView() {
  const { result, ready, isMock } = useResult();
  const [q, setQ] = useState("");
  const [onlyInhibited, setOnlyInhibited] = useState(false);
  const [onlyNoSpare, setOnlyNoSpare] = useState(false);
  const { items, matches, rejected, busy, error, csvInput, upload: uploadStoreroom } = useStoreroom(result.devices);
  const [sort, setSort] = useState<{ k: Key; dir: 1 | -1 }>({ k: "slot", dir: 1 });

  const byName = useMemo(() => new Map((matches ?? []).map((m) => [m.device_name, m])), [matches]);
  const counts = useMemo(() => {
    const c = { exact: 0, series_mismatch: 0, no_spare: 0 };
    for (const m of matches ?? []) c[m.match_type]++;
    return c;
  }, [matches]);

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return result.devices
      .filter((d) => (!onlyInhibited || d.inhibited) && (!onlyNoSpare || byName.get(d.name)?.match_type === "no_spare") &&
        (!needle || [d.name, d.catalog_number, d.raw_catalog_number, d.address, d.firmware, d.parent].some((v) => v?.toLowerCase().includes(needle))))
      .sort((a, b) => cmp(a, b, sort.k) * sort.dir);
  }, [result, q, onlyInhibited, onlyNoSpare, byName, sort]);

  // Machines are grouped from the full device list so a filter never breaks a parent chain.
  const groups = useMemo(() => groupByMachine(result.devices, matches), [result, matches]);
  const machineOf = useMemo(() => new Map(groups.flatMap((g) => g.devices.map((d) => [d.name, g.machine] as const))), [groups]);

  function exportCsv() {
    const url = URL.createObjectURL(new Blob([devicesToCsv(rows)], { type: "text/csv" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `${result.controller.name}-installed-base.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  if (!ready) return <Loading label="Loading installed base…" />;
  const c = result.controller;
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[1fr_22rem]">
    <div className="min-w-0">
      <section className="mb-4 border border-slate-300 bg-white p-3">
        <h1 className="text-lg font-semibold">{c.name}</h1>
        <dl className="mt-1 flex flex-wrap gap-x-8 gap-y-1 text-slate-700">
          <div><dt className="inline text-slate-500">Processor: </dt><dd className="inline">{c.processor_type ?? "—"}</dd></div>
          <div><dt className="inline text-slate-500">Firmware: </dt><dd className="inline">{c.firmware ?? "—"}</dd></div>
          <div><dt className="inline text-slate-500">Source: </dt><dd className="inline uppercase">{result.source_type}{isMock && " (mock)"}</dd></div>
          <div><dt className="inline text-slate-500">Devices: </dt><dd className="inline">{result.devices.length}</dd></div>
        </dl>
        {result.warnings.length > 0 && (
          <ul className="mt-2 list-disc border border-amber-300 bg-amber-50 py-1 pl-6 pr-2 text-amber-900">
            {result.warnings.map((w, i) => <li key={i}>{w}</li>)}
          </ul>
        )}
      </section>

      <div className="mb-2 flex flex-wrap items-center gap-3">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by name, catalog #, address…" aria-label="Filter devices"
          className="w-72 border border-slate-400 bg-white px-2 py-1" />
        <label className="flex items-center gap-1"><input type="checkbox" checked={onlyInhibited} onChange={(e) => setOnlyInhibited(e.target.checked)} /> Inhibited only</label>
        <label className="flex items-center gap-1"><input type="checkbox" checked={onlyNoSpare} disabled={!matches} onChange={(e) => setOnlyNoSpare(e.target.checked)} /> Only devices without spares</label>
        <input ref={csvInput} type="file" accept=".csv" className="hidden" aria-label="Storeroom CSV" onChange={(e) => uploadStoreroom(e.target.files?.[0])} />
        <button onClick={() => csvInput.current?.click()} disabled={busy} className="border border-slate-400 bg-white px-3 py-1 hover:bg-slate-200 disabled:opacity-50">{busy ? "Matching…" : "Upload storeroom CSV"}</button>
        <span className="text-slate-500">{rows.length} of {result.devices.length}</span>
        <button onClick={exportCsv} className="ml-auto border border-slate-400 bg-white px-3 py-1 hover:bg-slate-200">Export CSV</button>
      </div>

      {error != null && <ErrorNotice error={error} className="mb-2" />}
      {matches && (
        <p className="mb-2 border border-slate-300 bg-white p-2">
          Spares ({items.length} storeroom items{!API_CONFIGURED && ", mock matcher"}):{" "}
          <span className="font-semibold text-green-800">{counts.exact} covered</span> ·{" "}
          <span className="font-semibold text-amber-800">{counts.series_mismatch} series mismatch</span> ·{" "}
          <span className="font-semibold text-red-800">{counts.no_spare} no spare</span>
          {rejected.length > 0 && <span className="ml-2 text-slate-600">{rejected.length} CSV rows rejected ({rejected.slice(0, 3).map((r) => `row ${r.row}: ${r.reason}`).join("; ")}{rejected.length > 3 ? "…" : ""})</span>}
        </p>
      )}

      {rows.length === 0 && <p className="border border-slate-300 bg-white px-2 py-4 text-center text-slate-500">No devices match.</p>}
      {groups.map((g) => {
        const groupRows = rows.filter((d) => machineOf.get(d.name) === g.machine);
        if (groupRows.length === 0) return null;
        return (
          <section key={g.machine} aria-label={`Machine ${g.machine}`} className="mb-4">
            <div className="flex flex-wrap items-baseline gap-x-4 border border-b-0 border-slate-300 bg-slate-100 px-2 py-1.5">
              <h2 className="font-semibold">{g.machine}</h2>
              <span className="text-slate-600">{g.devices.length} devices</span>
              {matches && <CoverageSummary g={g} />}
            </div>
            <table className="w-full border-collapse border border-slate-300 bg-white text-left">
              <thead className="bg-slate-200">
                <tr>
                  {HEADERS.map(([k, label]) => (
                    <th key={k} scope="col" aria-sort={sort.k === k ? (sort.dir === 1 ? "ascending" : "descending") : "none"} className="border-b border-slate-300 px-2 py-1.5">
                      <button onClick={() => setSort((s) => ({ k, dir: s.k === k && s.dir === 1 ? -1 : 1 }))} className="font-semibold hover:underline">
                        {label}{sort.k === k ? (sort.dir === 1 ? " ▲" : " ▼") : ""}
                      </button>
                    </th>
                  ))}
                  <th scope="col" className="border-b border-slate-300 px-2 py-1.5 font-semibold">Spares</th>
                </tr>
              </thead>
              <tbody>
                {groupRows.map((d) => (
                  <tr key={d.name} className="border-b border-slate-200 odd:bg-white even:bg-slate-50 hover:bg-sky-50">
                    <td className="px-2 py-1"><Link className="text-sky-800 underline" href={`/devices/${encodeURIComponent(d.name)}`}>{d.name}</Link>{d.is_controller && <span className="ml-1 text-xs text-slate-500">(controller)</span>}</td>
                    <td className="px-2 py-1 font-mono">{d.catalog_number}</td>
                    <td className="px-2 py-1">{d.series ?? "—"}</td>
                    <td className="px-2 py-1 font-mono">{d.firmware ?? "—"}</td>
                    <td className="px-2 py-1">{d.slot ?? "—"}</td>
                    <td className="px-2 py-1 font-mono">{d.address ?? "—"}</td>
                    <td className="px-2 py-1">{d.inhibited ? <span className="bg-amber-200 px-1.5 font-semibold text-amber-900">INHIBITED</span> : "No"}</td>
                    <td className="px-2 py-1"><SparesCell m={byName.get(d.name)} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        );
      })}
    </div>
    <Copilot devices={result.devices} items={items} />
    </div>
  );
}

/** Per-machine spare coverage, counted over all of the machine's devices (not just filtered rows). */
function CoverageSummary({ g }: { g: MachineGroup }) {
  const c = g.coverage;
  return (
    <span>
      Spares: <span className="font-semibold text-green-800">{c.exact} covered</span> ·{" "}
      <span className="font-semibold text-amber-800">{c.series_mismatch} series mismatch</span> ·{" "}
      <span className="font-semibold text-red-800">{c.no_spare} no spare</span>
      {c.unknown > 0 && <> · <span className="text-slate-600">{c.unknown} not matched</span></>}
    </span>
  );
}
