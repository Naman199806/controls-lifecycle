/** Offline sample for the fleet page: fictional plants. Used only with no API configured; changes last until reload. */
import { samplePc } from "../plant-pc/mock";
import type { Collector, CollectorDetail, CollectorPage, ReleaseList } from "./types";

const at = (s: number) => new Date(Date.now() - s * 1000).toISOString();

const make = (over: Partial<Collector> & Pick<Collector, "id" | "site">): Collector => ({
  tenant_id: "t-a", tenant: "Sample Plant A", version: "1.3.0", ring: "stable", last_heartbeat: at(20), applied_config_version: 2,
  latest_config_version: 2, pending_config: false, config_error: null, update_status: null, update_version: null, update_detail: null,
  updates_paused: false, offered_version: null, key_id: null, opens_every_line: false, pc: samplePc(over.site), ...over,
});

let details: Record<string, CollectorDetail> | null = null;
let releases: ReleaseList["items"] | null = null;

function state() {
  if (!details) {
    const doc = { read: { period_ms: 1000 }, blocked_windows: [{ start: "05:45", end: "06:30" }] };
    const rows = [
      make({ id: "s-1", site: "Line 1", ring: "canary", version: "1.4.0", update_status: "updated", update_version: "1.4.0" }),
      make({ id: "s-2", site: "Line 2", key_id: "0193c000-0000-7000-8000-000000000k01", opens_every_line: true, offered_version: "1.4.0", update_status: "rolled_back", update_version: "1.3.1", update_detail: "it never reported healthy within 300 s of starting 1.3.1" }),
      make({ id: "s-3", site: "Line 4", tenant_id: "t-b", tenant: "Sample Plant B", last_heartbeat: at(900), latest_config_version: 3, pending_config: true,
        update_status: "failed", update_version: "1.3.1", update_detail: "refused: release signature does not match: the manifest was not signed with our key" }),
    ];
    details = Object.fromEntries(rows.map((c) => [c.id, {
      collector: c, diagnostics: [],
      configs: Array.from({ length: c.latest_config_version }, (_, i) => c.latest_config_version - i).map((version) => ({
        version, document: version === 1 ? { read: { period_ms: 2000 } } : doc, note: version === 1 ? "First tag map" : "Shift start blocked",
        reverted_from: null, created_by: null, created_at: at(86400 * (c.latest_config_version - version + 1)),
      })),
    } satisfies CollectorDetail]));
    const release = { blockers: [], paused: false, hosted: true, file_ready: true };
    releases = [{ version: "1.4.0", stage: "canary", published_at: at(3600), ...release },
                { version: "1.3.1", stage: "halted", published_at: at(86400 * 3), ...release }];
  }
  return { details, releases: releases! };
}

export const mockList = (): CollectorPage => ({ items: Object.values(state().details).map((d) => d.collector), next_cursor: null, staff: true });
export const mockDetail = (id: string): CollectorDetail => structuredClone(state().details[id]);
export const mockReleases = (): ReleaseList => ({ items: structuredClone(state().releases) });

export function mockPush(id: string, document: Record<string, unknown>, note: string, revertedFrom: number | null = null): CollectorDetail {
  const d = state().details[id];
  const version = d.collector.latest_config_version + 1;
  d.configs.unshift({ version, document, note, reverted_from: revertedFrom, created_by: null, created_at: at(0) });
  d.collector = { ...d.collector, latest_config_version: version, pending_config: true, config_error: null };
  return mockDetail(id);
}

export function mockRevert(id: string, version: number): CollectorDetail {
  const old = state().details[id].configs.find((c) => c.version === version)!;
  return mockPush(id, old.document, `Revert to version ${version}`, version);
}

export function mockDiagnostics(id: string): CollectorDetail {
  const d = state().details[id];
  if (!d.diagnostics.length) d.diagnostics.unshift({ id: "d-1", requested_at: at(0), received_at: null, expires_at: at(-86400 * 30) });
  return mockDetail(id);
}

export function mockRing(id: string, ring: Collector["ring"]): CollectorDetail {
  state().details[id].collector.ring = ring;
  return mockDetail(id);
}

export function mockStage(version: string, stage: "all" | "halted"): ReleaseList {
  state().releases.find((r) => r.version === version)!.stage = stage;
  return mockReleases();
}

export function mockPause(version: string, paused: boolean): ReleaseList {
  state().releases.find((r) => r.version === version)!.paused = paused;
  return mockReleases();
}

export function mockUpdates(id: string, paused: boolean): CollectorDetail {
  const d = state().details[id];
  d.collector = { ...d.collector, updates_paused: paused, offered_version: paused || d.collector.version === "1.4.0" ? null : "1.4.0" };
  return mockDetail(id);
}
