/**
 * Offline stand-in for the alerts API (mock mode: no NEXT_PUBLIC_INGEST_URL). Synthetic data only.
 * `?mock=empty|error|loading` on /alerts shows the other list states in mock mode (screenshots, demos).
 */
import { ApiError } from "../../lib/api/client";
import { MOCK_BULLETIN } from "../troubleshoot/fixes-mock";
import { bulletinAlert, markLocally, mergeAlerts } from "./logic";
import type { Alert, AlertKind, AlertPreferences, MarkResult } from "./types";

export type MockScenario = "data" | "empty" | "error" | "loading";

export function scenarioFrom(value: string | null | undefined): MockScenario {
  return value === "empty" || value === "error" || value === "loading" ? value : "data";
}

const SRC = "https://vendor.example/lifecycle-notices/1756-L61";

export function seedAlerts(now: Date = new Date()): Alert[] {
  const at = (hoursAgo: number) => new Date(now.getTime() - hoursAgo * 3_600_000).toISOString();
  const base = { device_id: null, machine_id: null, storeroom_id: null, source_url: null, source_note: null, read: false };
  return [
    {
      ...base, id: "0193b1a0-0000-7000-8000-000000000006", kind: "lifecycle_change", created_at: at(2),
      title: "1756-L61/B is now Discontinued", catalog_number: "1756-L61/B", old_value: "active_mature", new_value: "discontinued",
      body: "Main PLC on Filler 2: lifecycle status changed from Active mature to Discontinued (Rockwell Automation, checked 2026-12-01).",
      device_id: "dev-plc-filler-2", machine_id: "m-filler-2", source_url: SRC, source_note: "Confirmed lifecycle record",
    },
    {
      ...base, id: "0193b1a0-0000-7000-8000-000000000005", kind: "risk_threshold", created_at: at(2),
      title: "1756-L61/B risk is now 82 (critical)", catalog_number: "1756-L61/B", old_value: "46", new_value: "82",
      body: "Main PLC on Filler 2: risk score rose from 46 to 82, at or above the alert threshold of 50. A planning signal for spares and lifecycle exposure; it does not say whether a part is compatible or safe to install.",
      device_id: "dev-plc-filler-2", machine_id: "m-filler-2", source_note: "Rule verdict: risk weights risk-1.0.0",
    },
    {
      ...base, id: "0193b1a0-0000-7000-8000-000000000004", kind: "spare_zero", created_at: at(5),
      title: "No spare 1756-IB16/A left in Main storeroom", catalog_number: "1756-IB16/A", old_value: "2", new_value: "0",
      body: "Main storeroom went from 2 to 0 of 1756-IB16/A. 6 installed devices use this part.",
      storeroom_id: "room-main", source_note: "Storeroom import",
    },
    {
      ...base, id: "0193b1a0-0000-7000-8000-000000000003", kind: "lifecycle_change", created_at: at(28), read: true,
      title: "22F-D013N104 is now End of life", catalog_number: "22F-D013N104", old_value: "active", new_value: "end_of_life",
      body: "Conveyor drive 3 on Packer 1: lifecycle status changed from Active to End of life (Rockwell Automation, checked 2026-11-28).",
      device_id: "dev-drive-3", machine_id: "m-packer-1", source_url: "https://vendor.example/lifecycle-notices/22F", source_note: "Confirmed lifecycle record",
    },
    {
      ...base, id: "0193b1a0-0000-7000-8000-000000000002", kind: "spare_zero", created_at: at(75), read: true,
      title: "No spare 6ES7 315-2EH14-0AB0 left in Line 2 cage", catalog_number: "6ES7 315-2EH14-0AB0", old_value: "1", new_value: "0",
      body: "Line 2 cage went from 1 to 0 of 6ES7 315-2EH14-0AB0. 1 installed device uses this part.",
      storeroom_id: "room-cage-2", source_note: "Storeroom import",
    },
  ];
}

export interface MockAlertDb { alerts: Alert[]; prefs: AlertPreferences }

/** The demo service bulletin (brief 108) as GET /bulletin-alerts returns it, raised 8 hours ago. */
export function seedBulletins(now: Date = new Date()): Alert[] {
  const created = new Date(now.getTime() - 8 * 3_600_000).toISOString();
  return [bulletinAlert({ ...MOCK_BULLETIN, created_at: created })];
}

export const newMockDb = (now?: Date): MockAlertDb => ({
  alerts: mergeAlerts(seedAlerts(now), seedBulletins(now)), prefs: { digest_opt_out: false, updated_at: null },
});

const unread = (db: MockAlertDb) => db.alerts.filter((a) => !a.read).length;

export const mockOps = {
  list(db: MockAlertDb, scenario: MockScenario, q: { unread_only?: boolean; kind?: AlertKind } = {}) {
    if (scenario === "error") {
      throw new ApiError("STORE_UNAVAILABLE", "Alerts could not be loaded. Try again in a minute.", 503, "req-mock-7f3a");
    }
    const all = scenario === "empty" ? [] : db.alerts;
    const items = all.filter((a) => (!q.unread_only || !a.read) && (!q.kind || a.kind === q.kind));
    return { items, next_cursor: null, unread_count: scenario === "empty" ? 0 : unread(db) };
  },
  markRead(db: MockAlertDb, ids: string[]): MarkResult {
    const before = unread(db);
    db.alerts = markLocally(db.alerts, ids);
    return { marked: before - unread(db), unread: unread(db) };
  },
  markAll(db: MockAlertDb): MarkResult {
    const before = unread(db);
    db.alerts = markLocally(db.alerts, "all");
    return { marked: before, unread: 0 };
  },
  setPrefs(db: MockAlertDb, optOut: boolean, now = new Date()): AlertPreferences {
    db.prefs = { digest_opt_out: optOut, updated_at: now.toISOString() };
    return db.prefs;
  },
};
