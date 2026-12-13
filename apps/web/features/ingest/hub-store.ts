/**
 * Import history for the Data hub (brief 187). The API has no per-import log yet, so each importer on this device writes
 * one record when it finishes (kept in localStorage, newest 200). Sample mode adds a synthetic history so the hub has
 * something to show; `?empty=1` (an empty tenant) gets none. Read only toward plant systems.
 */
import { API_CONFIGURED } from "@/lib/api";
import { emptyDemo, getFirstDayCounts, firstLineId } from "../onboarding/first-day-api";
import { listConnections } from "../connections/api";
import { buildRows, type HubRow, type ImportRecord, type SourceKey } from "./hub-logic";

export const HISTORY_KEY = "rl.import.history.v1";
export const HISTORY_EVENT = "import-history:changed";
const MAX = 200;

function read(): ImportRecord[] {
  try {
    const v = JSON.parse(window.localStorage.getItem(HISTORY_KEY) ?? "[]") as unknown;
    return Array.isArray(v) ? (v as ImportRecord[]) : [];
  } catch { return []; }
}

/** Called by an importer when it finishes, whether it worked or not. Never throws: history is a help, not a blocker. */
export function recordImport(r: Omit<ImportRecord, "id" | "at" | "by"> & { by?: string }): void {
  if (typeof window === "undefined") return;
  try {
    const rec: ImportRecord = { ...r, id: `imp-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
      at: new Date().toISOString(), by: r.by ?? "You" };
    window.localStorage.setItem(HISTORY_KEY, JSON.stringify([rec, ...read()].slice(0, MAX)));
    window.dispatchEvent(new Event(HISTORY_EVENT));
  } catch { /* storage blocked */ }
}

const H = 3_600_000;
function demoHistory(now: number): ImportRecord[] {
  const at = (h: number) => new Date(now - h * H).toISOString();
  const cols = [{ header: "Stop start", field: "start" }, { header: "Stop end", field: "end" }, { header: "Machine", field: "machine" }, { header: "Reason", field: "reason" }];
  return [
    { id: "demo-stops-1", source: "stops", at: at(3), by: "Priya (maintenance)", file: "stop-log-nov.xlsx", result: "ok", rowsIn: 86, rowsSkipped: 4,
      message: "4 rows skipped: no end time and no duration (rows 12, 31, 32, 60).",
      preview: { summary: "Stop log. 86 rows in, 4 skipped.", columns: cols,
        rows: [{ "Stop start": "2026-11-02 06:10", "Stop end": "2026-11-02 06:25", Machine: "Filler 2", Reason: "Jam at infeed" },
          { "Stop start": "2026-11-02 09:40", "Stop end": "2026-11-02 09:52", Machine: "Packer 1", Reason: "Label missing" }] } },
    { id: "demo-wo-1", source: "work_orders", at: at(52), by: "Priya (maintenance)", file: "work-orders-q4.csv", result: "ok", rowsIn: 214, rowsSkipped: 0 },
    { id: "demo-assets-1", source: "assets", at: at(24 * 12), by: "Sam (engineer)", file: "asset-register.xlsx", result: "ok", rowsIn: 41, rowsSkipped: 2,
      message: "2 rows skipped: no machine name (rows 8, 9)." },
    { id: "demo-plc-1", source: "plc", at: at(1.5), by: "Sam (engineer)", file: "Filler_Line3.L5X", result: "ok", rowsIn: 6, rowsSkipped: 0 },
    { id: "demo-store-0", source: "storeroom", at: at(30), by: "Priya (maintenance)", file: "storeroom-2026.xlsx", result: "ok", rowsIn: 530, rowsSkipped: 0 },
    { id: "demo-store-1", source: "storeroom", at: at(5), by: "Priya (maintenance)", file: "storeroom-dec.xlsx", result: "failed", rowsIn: 0, rowsSkipped: 0,
      message: "Column 'Part' missing: map 'Catalog no' to it." },
    { id: "demo-man-1", source: "manuals", at: at(26), by: "Sam (engineer)", file: "PowerFlex-755-manual.pdf", result: "ok", rowsIn: 3, rowsSkipped: 0 },
  ];
}

/** Newest first. */
export function loadHistory(): ImportRecord[] {
  const mine = read();
  const demo = !API_CONFIGURED && !emptyDemo() ? demoHistory(Date.now()) : [];
  return [...mine, ...demo].sort((a, b) => (a.at < b.at ? 1 : -1));
}

export interface HubData { rows: HubRow[]; history: ImportRecord[]; now: Date }

export async function loadHub(homeLineId: string | null): Promise<HubData> {
  const now = new Date();
  const lineId = await firstLineId(homeLineId).catch(() => null);
  const [counts, conns] = await Promise.all([
    getFirstDayCounts(lineId),
    listConnections().catch(() => []),
  ]);
  const seen = conns.map((c) => c.last_seen).filter((s): s is string => !!s).sort();
  const history = loadHistory();
  const rows = buildRows({ counts, history, lineId, now,
    connections: conns.length ? { count: conns.length, lastSeen: seen[seen.length - 1] ?? null } : null });
  return { rows, history, now };
}

export const historyFor = (history: ImportRecord[], key: SourceKey) => history.filter((h) => h.source === key);
