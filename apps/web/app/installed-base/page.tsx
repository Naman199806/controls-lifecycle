"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useResult } from "@/lib/store";
import { devicesToCsv } from "@/lib/csv";
import type { Device } from "@/lib/types";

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

export default function InstalledBase() {
  const { result, ready, isMock } = useResult();
  const [q, setQ] = useState("");
  const [onlyInhibited, setOnlyInhibited] = useState(false);
  const [sort, setSort] = useState<{ k: Key; dir: 1 | -1 }>({ k: "slot", dir: 1 });

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return result.devices
      .filter((d) => (!onlyInhibited || d.inhibited) &&
        (!needle || [d.name, d.catalog_number, d.raw_catalog_number, d.address, d.firmware, d.parent].some((v) => v?.toLowerCase().includes(needle))))
      .sort((a, b) => cmp(a, b, sort.k) * sort.dir);
  }, [result, q, onlyInhibited, sort]);

  function exportCsv() {
    const url = URL.createObjectURL(new Blob([devicesToCsv(rows)], { type: "text/csv" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `${result.controller.name}-installed-base.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  if (!ready) return <p>Loading…</p>;
  const c = result.controller;
  return (
    <div>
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
        <span className="text-slate-500">{rows.length} of {result.devices.length}</span>
        <button onClick={exportCsv} className="ml-auto border border-slate-400 bg-white px-3 py-1 hover:bg-slate-200">Export CSV</button>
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
          </tr>
        </thead>
        <tbody>
          {rows.map((d) => (
            <tr key={d.name} className="border-b border-slate-200 odd:bg-white even:bg-slate-50 hover:bg-sky-50">
              <td className="px-2 py-1"><Link className="text-sky-800 underline" href={`/devices/${encodeURIComponent(d.name)}`}>{d.name}</Link>{d.is_controller && <span className="ml-1 text-xs text-slate-500">(controller)</span>}</td>
              <td className="px-2 py-1 font-mono">{d.catalog_number}</td>
              <td className="px-2 py-1">{d.series ?? "—"}</td>
              <td className="px-2 py-1 font-mono">{d.firmware ?? "—"}</td>
              <td className="px-2 py-1">{d.slot ?? "—"}</td>
              <td className="px-2 py-1 font-mono">{d.address ?? "—"}</td>
              <td className="px-2 py-1">{d.inhibited ? <span className="bg-amber-200 px-1.5 font-semibold text-amber-900">INHIBITED</span> : "No"}</td>
            </tr>
          ))}
          {rows.length === 0 && <tr><td colSpan={HEADERS.length} className="px-2 py-4 text-center text-slate-500">No devices match.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
