"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useResult } from "@/lib/store";
import { API_CONFIGURED } from "@/lib/api";
import { Copilot } from "@/features/copilot/copilot";
import { useStoreroom } from "@/features/storeroom/use-storeroom";
import { SparesCell } from "@/features/storeroom/spares-cell";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, EmptyState, Input, PageHeader, Select, Skeleton, StatusPill, Td, Th, cx } from "@/components/ui/primitives";
import { lifecycleOf, STATUS_RANK } from "@/features/risk/lifecycle";
import { DEMO_LIFECYCLE, LifecycleSourceNote } from "@/features/risk/lifecycle-source";
import { devicesToCsv } from "@/lib/csv";
import type { Device } from "@/lib/types";
import { groupByMachine, type MachineGroup } from "./group-by-machine";
import { deviceHref, storedIdFor } from "@/features/plants/device-ref";
import { loadDeviceIndex } from "@/features/plants/device-index-load";
import { useLoad } from "@/features/plants/use-load";
import { CategoryLabel } from "@/features/plants/category-icon";
import { categoryLabel, matchesCategory, toCategory, type CategoryFilter } from "@/features/plants/equipment";
import { buildEquipmentRows, categoryOptions, filterEquipment } from "./plant-equipment";
import { EquipmentSection, loadPlantEquipment } from "./equipment-section";
import { PartChip } from "@/components/parts/part-chip";

type Key = "status" | "name" | "catalog_number" | "series" | "firmware" | "slot" | "address" | "inhibited";
const HEADERS: [Key, string][] = [
  ["status", "Status"], ["catalog_number", "Catalog no."], ["name", "Name"], ["series", "Series"], ["firmware", "Firmware"],
  ["slot", "Slot"], ["address", "Address"], ["inhibited", "Inhibited"],
];

const statusOf = (d: Device) => lifecycleOf(d.catalog_number, DEMO_LIFECYCLE).status;

function cmp(a: Device, b: Device, k: Key): number {
  // "status" ascending means worst first (risk order), then slot.
  if (k === "status") return STATUS_RANK[statusOf(b)] - STATUS_RANK[statusOf(a)] || cmp(a, b, "slot");
  const x = a[k], y = b[k];
  if (x == null && y == null) return 0;
  if (x == null) return 1; // blanks last
  if (y == null) return -1;
  return typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
}

function LoadingView() {
  return (
    <div role="status" aria-live="polite" className="space-y-4">
      <span className="sr-only">Loading installed base…</span>
      <Skeleton className="h-8 w-64" />
      <Skeleton className="h-10 w-full" />
      {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-6 w-full" />)}
    </div>
  );
}

export function InstalledBaseView() {
  const { result, ready, isMock } = useResult();
  const [q, setQ] = useState("");
  const [onlyInhibited, setOnlyInhibited] = useState(false);
  const [onlyNoSpare, setOnlyNoSpare] = useState(false);
  const [category, setCategory] = useState<CategoryFilter>("all");
  // Whole machines across every plant (compressors, robots, CNC, tools, instruments), next to the PLC devices.
  const equipment = useLoad(loadPlantEquipment, []);
  const equipmentRows = useMemo(() => buildEquipmentRows(equipment.data ?? [], DEMO_LIFECYCLE), [equipment.data]);
  const shownEquipment = useMemo(() => filterEquipment(equipmentRows, category, q), [equipmentRows, category, q]);
  const showDevices = matchesCategory("plc_cell", category);
  const { items, matches, rejected, busy, error, csvInput, upload: uploadStoreroom } = useStoreroom(result.devices);
  const [sort, setSort] = useState<{ k: Key; dir: 1 | -1 }>({ k: "status", dir: 1 });
  // Device pages are addressed by stored id. Until the index loads, names show without a link.
  const index = useLoad(loadDeviceIndex, []);
  const idx = index.data ?? (index.error != null ? new Map<string, string>() : null);
  const linkOf = (d: Device): string | null | undefined => (idx ? (storedIdFor(idx, d) ?? null) : undefined);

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

  if (!ready) return <LoadingView />;
  const c = result.controller;
  if (result.devices.length === 0) {
    return (
      <>
        <PageHeader title="Installed base" />
        <EmptyState title="No devices yet" body="The installed base lists every device from your PLC project exports, grouped by machine. Upload a project file to fill it."
          action={<ButtonLink href="/" variant="primary">Upload file</ButtonLink>} />
      </>
    );
  }
  return (
    <div className="mx-auto grid max-w-[1400px] items-start gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
    <div className="min-w-0 space-y-4">
      <PageHeader
        title="Installed base"
        eyebrow={<>Project <span className="font-mono">{c.name}</span></>}
        description={
          <span className="flex flex-wrap gap-x-4 gap-y-1">
            <span>Processor <span className="font-mono text-ink">{c.processor_type ?? "—"}</span></span>
            <span>Firmware <span className="font-mono text-ink">{c.firmware ?? "—"}</span></span>
            <span>Source <span className="uppercase text-ink">{result.source_type}</span>{isMock && " (mock)"}</span>
            <span className="tabular-nums">Devices <span className="text-ink">{result.devices.length}</span></span>
          </span>
        }
        actions={<LifecycleSourceNote />}
      />
      {result.warnings.length > 0 && (
        <ul className="list-disc rounded-lg border border-status-eol/40 bg-status-eol-soft py-2 pl-7 pr-3 text-sm text-ink">
          {result.warnings.map((w, i) => <li key={i}>{w}</li>)}
        </ul>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by name, catalog #, model…" aria-label="Filter devices and equipment"
          className="h-10 w-full sm:w-72" />
        <Select value={category} onChange={(e) => setCategory(toCategory(e.target.value) ?? "all")} aria-label="Filter by equipment category"
          className="h-10 w-full sm:w-64">
          <option value="all">All categories</option>
          {categoryOptions(equipmentRows, result.devices.length > 0).map((c) => <option key={c} value={c}>{categoryLabel(c)}</option>)}
        </Select>
        <label className="flex h-10 items-center gap-2 text-ink"><input type="checkbox" className="size-4 accent-accent" checked={onlyInhibited} onChange={(e) => setOnlyInhibited(e.target.checked)} /> Inhibited only</label>
        <label className="flex h-10 items-center gap-2 text-ink"><input type="checkbox" className="size-4 accent-accent" checked={onlyNoSpare} disabled={!matches} onChange={(e) => setOnlyNoSpare(e.target.checked)} /> Only devices without spares</label>
        <input ref={csvInput} type="file" accept=".csv" className="hidden" aria-label="Storeroom CSV" onChange={(e) => uploadStoreroom(e.target.files?.[0])} />
        <Button className="h-10" onClick={() => csvInput.current?.click()} disabled={busy}>{busy ? "Matching…" : "Upload storeroom CSV"}</Button>
        {showDevices && <span className="text-xs tabular-nums text-ink-muted">{rows.length} of {result.devices.length} devices</span>}
        <Button className="ml-auto h-10" onClick={exportCsv}>Export CSV</Button>
      </div>

      {error != null && <ErrorNotice error={error} />}
      {matches && (
        <Card className="px-4 py-3 text-sm">
          <span className="text-ink-muted">Spares ({items.length} storeroom items{!API_CONFIGURED && ", mock matcher"}):</span>{" "}
          <CoverageChips c={{ ...counts, unknown: 0 }} />
          {rejected.length > 0 && <span className="ml-2 text-ink-muted">{rejected.length} CSV rows rejected ({rejected.slice(0, 3).map((r) => `row ${r.row}: ${r.reason}`).join("; ")}{rejected.length > 3 ? "…" : ""})</span>}
        </Card>
      )}

      {(category === "all" || !showDevices) && (
        <EquipmentSection rows={shownEquipment} total={equipmentRows.length} loading={!equipment.data && equipment.error == null} error={equipment.error} />
      )}

      {showDevices && rows.length === 0 && <EmptyState title="No devices match" body="Clear the filter or the checkboxes to see every device." />}
      {showDevices && groups.map((g) => {
        const groupRows = rows.filter((d) => machineOf.get(d.name) === g.machine);
        if (groupRows.length === 0) return null;
        return (
          <section key={g.machine} aria-label={`Machine ${g.machine}`} className="rounded-lg border border-line bg-surface shadow-card">
            <div className="sticky top-0 z-10 flex flex-wrap items-baseline gap-x-4 gap-y-1 rounded-t-lg border-b border-line bg-surface-sunken px-4 py-2">
              <h2 className="text-sm font-semibold text-ink">{g.machine}</h2>
              <CategoryLabel category="plc_cell" />
              <span className="text-xs tabular-nums text-ink-muted">{g.devices.length} devices</span>
              {matches && <CoverageSummary g={g} />}
            </div>
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full border-collapse text-sm">
                <thead>
                  <tr>
                    {HEADERS.map(([k, label]) => (
                      <Th key={k} scope="col" aria-sort={sort.k === k ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
                        <button onClick={() => setSort((s) => ({ k, dir: s.k === k && s.dir === 1 ? -1 : 1 }))} className="inline-flex items-center gap-1 uppercase tracking-wide hover:text-ink">
                          {label}{sort.k === k ? <span aria-hidden>{sort.dir === 1 ? "▲" : "▼"}</span> : ""}
                        </button>
                      </Th>
                    ))}
                    <Th scope="col">Spares</Th>
                  </tr>
                </thead>
                <tbody>
                  {groupRows.map((d) => (
                    <tr key={d.name} className="hover:bg-surface-sunken">
                      <Td><StatusPill status={statusOf(d)} /></Td>
                      <Td><PartChip catalog={d.catalog_number} /></Td>
                      <Td><DeviceLink d={d} storedId={linkOf(d)} /></Td>
                      <Td className="text-ink-muted">{d.series ?? "—"}</Td>
                      <Td className="font-mono text-xs">{d.firmware ?? "—"}</Td>
                      <Td className="tabular-nums">{d.slot ?? "—"}</Td>
                      <Td className="font-mono text-xs">{d.address ?? "—"}</Td>
                      <Td>{d.inhibited ? <Badge tone="accent">Inhibited</Badge> : <span className="text-ink-muted">No</span>}</Td>
                      <Td><SparesCell m={byName.get(d.name)} /></Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <ul className="divide-y divide-line md:hidden">
              {groupRows.map((d) => (
                <li key={d.name} className="px-4 py-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <PartChip catalog={d.catalog_number} />
                      <div><DeviceLink d={d} storedId={linkOf(d)} /></div>
                    </div>
                    <StatusPill status={statusOf(d)} />
                  </div>
                  <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
                    <dt className="text-ink-muted">Slot / address</dt><dd className="font-mono text-ink">{[d.slot != null ? `Slot ${d.slot}` : null, d.address].filter(Boolean).join(" · ") || "—"}</dd>
                    <dt className="text-ink-muted">Firmware</dt><dd className="font-mono text-ink">{d.firmware ?? "—"}</dd>
                    <dt className="text-ink-muted">Series</dt><dd className="text-ink">{d.series ?? "—"}</dd>
                  </dl>
                  {(d.inhibited || byName.has(d.name)) && (
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      {d.inhibited && <Badge tone="accent">Inhibited</Badge>}
                      {byName.has(d.name) && <SparesCell m={byName.get(d.name)} />}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
    <Copilot devices={result.devices} items={items} />
    </div>
  );
}

/**
 * Links by stored device id. `storedId` undefined: index still loading (plain text). null: the device is
 * only in this session's upload, not saved on a machine, so its page is opened by tag name (the one case).
 */
function DeviceLink({ d, storedId }: { d: Device; storedId: string | null | undefined }) {
  const cls = "font-medium text-ink hover:text-accent-strong hover:underline";
  return (
    <>
      {storedId === undefined ? <span className="font-medium text-ink">{d.name}</span>
        : <Link className={cls} href={storedId ? deviceHref(storedId) : `/devices/${encodeURIComponent(d.name)}`}>{d.name}</Link>}
      {d.is_controller && <span className="ml-1.5 text-xs text-ink-muted">controller</span>}
    </>
  );
}

function CoverageChips({ c }: { c: MachineGroup["coverage"] }) {
  const chip = "font-semibold tabular-nums";
  return (
    <span className="text-sm">
      <span className={cx(chip, "text-success")}>{c.exact} covered</span> ·{" "}
      <span className={cx(chip, "text-status-eol")}>{c.series_mismatch} series mismatch</span> ·{" "}
      <span className={cx(chip, "text-danger")}>{c.no_spare} no spare</span>
      {c.unknown > 0 && <> · <span className="text-ink-muted">{c.unknown} not matched</span></>}
    </span>
  );
}

/** Per-machine spare coverage, counted over all of the machine's devices (not just filtered rows). */
function CoverageSummary({ g }: { g: MachineGroup }) {
  return <span className="text-xs"><span className="text-ink-muted">Spares: </span><CoverageChips c={g.coverage} /></span>;
}
