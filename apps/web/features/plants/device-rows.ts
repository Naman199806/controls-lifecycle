/**
 * Machine device table: rows joined from devices, spare matches, lifecycle status and risk scores,
 * then filtered and sorted. Pure so it can be unit-tested. Display-only.
 */
import type { LifecycleStatus } from "../../components/ui/primitives";
import type { Match, RiskBand, StoredDevice } from "../../lib/types";
import { lifecycleOf, STATUS_RANK } from "../risk/lifecycle";

export interface DeviceRow {
  id: string;
  name: string;
  catalog: string;
  vendor: string;
  description: string | null;
  slot: number | null;
  address: string | null;
  firmware: string | null;
  isController: boolean;
  status: LifecycleStatus;
  match: Match | undefined;
  score: number | undefined;
  band: RiskBand | undefined;
}

export function buildRows(
  devices: StoredDevice[],
  opts: { demoLifecycle: boolean; matchOf: (catalog: string) => Match | undefined; scoreOf: (id: string) => { score: number; band: RiskBand } | undefined },
): DeviceRow[] {
  return devices.map((d) => {
    const lc = lifecycleOf(d.device.catalog_number, opts.demoLifecycle);
    const s = opts.scoreOf(d.id);
    return {
      id: d.id, name: d.device.name, catalog: d.device.catalog_number, vendor: d.device.vendor,
      description: lc.description, slot: d.device.slot ?? null, address: d.device.address ?? null,
      firmware: d.device.firmware ?? null, isController: d.device.is_controller, status: lc.status,
      match: opts.matchOf(d.device.catalog_number), score: s?.score, band: s?.band,
    };
  });
}

export interface RowFilter { status: LifecycleStatus | ""; vendor: string; noSpareOnly: boolean; q: string }
export const NO_FILTER: RowFilter = { status: "", vendor: "", noSpareOnly: false, q: "" };

/** "No spare" means the matcher found nothing usable: no match at all or a series mismatch. */
export function hasNoSpare(r: Pick<DeviceRow, "match">): boolean {
  return r.match?.match_type === "no_spare" || r.match?.match_type === "series_mismatch";
}

export function filterRows(rows: DeviceRow[], f: RowFilter): DeviceRow[] {
  const needle = f.q.trim().toUpperCase().replace(/\s+/g, "");
  return rows.filter((r) =>
    (!f.status || r.status === f.status) &&
    (!f.vendor || r.vendor === f.vendor) &&
    (!f.noSpareOnly || hasNoSpare(r)) &&
    (!needle || r.catalog.toUpperCase().replace(/\s+/g, "").includes(needle)));
}

/**
 * Default "risk" order: worst lifecycle status first, then highest risk score, then devices without
 * a spare, then name. `scoreDir` sorts by score alone (the Risk column toggle); unscored rows last.
 */
export function sortRows(rows: DeviceRow[], scoreDir: "asc" | "desc" | null = null): DeviceRow[] {
  if (scoreDir) {
    const sign = scoreDir === "asc" ? 1 : -1;
    return [...rows].sort((a, b) => {
      if (a.score == null && b.score == null) return 0;
      if (a.score == null) return 1;
      if (b.score == null) return -1;
      return (a.score - b.score) * sign;
    });
  }
  return [...rows].sort((a, b) =>
    STATUS_RANK[b.status] - STATUS_RANK[a.status] ||
    (b.score ?? -1) - (a.score ?? -1) ||
    Number(hasNoSpare(b)) - Number(hasNoSpare(a)) ||
    a.name.localeCompare(b.name, undefined, { numeric: true }));
}

export function vendorsOf(rows: DeviceRow[]): string[] {
  return [...new Set(rows.map((r) => r.vendor))].sort();
}

export interface RowStats { devices: number; eol: number; discontinued: number; noSpare: number }

export function rowStats(rows: DeviceRow[]): RowStats {
  return {
    devices: rows.length,
    eol: rows.filter((r) => r.status === "end_of_life").length,
    discontinued: rows.filter((r) => r.status === "discontinued").length,
    noSpare: rows.filter(hasNoSpare).length,
  };
}

/** Source documents and the most recent import time, from the stored devices. */
export function importInfo(devices: StoredDevice[]): { sources: string[]; lastImport: string | null } {
  const sources = [...new Set(devices.map((d) => d.source_document_id).filter((x): x is string => !!x))];
  const times = devices.map((d) => d.last_seen_at).filter((x): x is string => !!x).sort();
  return { sources, lastImport: times.at(-1) ?? null };
}
