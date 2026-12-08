/**
 * Offline stand-in for the PLC change tracking API (mock mode: no NEXT_PUBLIC_INGEST_URL). Synthetic data only:
 * two versions of the capper program (packages/parser/tests/fixtures/plc_change_v*.L5X), one stop in the week
 * before version 2 and five after, an incident. `?mock=empty|one|error|loading` on the page shows other states.
 */
import { stableId } from "../../lib/mock-ids";
import { MOCK_DIFF_BODY } from "./mock-diff";
import type {
  AttachResult, DiffSummary, FaultEvent, ImportResult, PlcDiff, PlcVersion, Timeline, TimelineVersion,
} from "./types";

export type MockScenario = "data" | "empty" | "one" | "error" | "loading";

export function scenarioFrom(value: string | null | undefined): MockScenario {
  const all: MockScenario[] = ["empty", "one", "error", "loading"];
  return all.includes(value as MockScenario) ? (value as MockScenario) : "data";
}

const DAY = 86_400_000;
const HOUR = 3_600_000;

function anchor(): number {
  const now = new Date();
  now.setUTCMinutes(0, 0, 0);
  return now.getTime() - 6 * DAY;                     // "Tuesday": version 2 was imported six days ago
}

const iso = (ms: number) => new Date(ms).toISOString();

export function mockVersions(machineId: string, scenario: MockScenario = "data"): PlcVersion[] {
  if (scenario === "empty") return [];
  const t = anchor();
  const v1: PlcVersion = {
    id: stableId("plc-v1", machineId), machine_id: machineId, document_id: stableId("doc-v1", machineId),
    sha256: "3f9a1c0e7b2d4a6f8e1c3b5d7f9a1c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a", filename: "Capper_Cell_2026-11-24.L5X",
    controller_name: "Capper_Cell", source: "upload", note: "Baseline after commissioning",
    counts: { programs: 1, routines: 2, rungs: 10, st_lines: 6, tags: 22, modules: 3 },
    imported_by: null, imported_at: iso(t - 14 * DAY),
  };
  const v2: PlcVersion = {
    ...v1, id: stableId("plc-v2", machineId), document_id: stableId("doc-v2", machineId),
    sha256: "a81c5e2f9d3b7a1c6e4f8b2d0a9c7e5f3b1d8a6c4e2f0b9d7a5c3e1f8b6d4a2c", filename: "Capper_Cell_2026-12-01.L5X",
    source: "collector", note: null, counts: { programs: 1, routines: 3, rungs: 11, st_lines: 6, tags: 23, modules: 4 },
    imported_at: iso(t),
  };
  return scenario === "one" ? [v1] : [v2, v1];
}

export function mockDiff(machineId: string, includeNoise = false): PlcDiff {
  const [v2, v1] = mockVersions(machineId);
  const keep = <T extends { noise: boolean }>(xs: T[]) => xs.filter((x) => includeNoise || !x.noise);
  return {
    change_id: stableId("plc-change", machineId), machine_id: machineId, from_version: v1, to_version: v2,
    counts: MOCK_DIFF_BODY.counts, noise: MOCK_DIFF_BODY.noise, truncated: false, include_noise: includeNoise,
    rungs: keep(MOCK_DIFF_BODY.rungs), tags: keep(MOCK_DIFF_BODY.tags), modules: MOCK_DIFF_BODY.modules,
    alarms: MOCK_DIFF_BODY.alarms, structure: MOCK_DIFF_BODY.structure, warnings: [], links: [],
    read_only_note: "Read-only: versions are exported program files. Nothing here connects to or changes the PLC; "
      + "changes go through your site's change process.",
  };
}

function events(machineId: string): FaultEvent[] {
  const t = anchor();
  const at = (h: number, code: string, minutes = 12): FaultEvent => ({
    id: stableId("plc-stop", machineId, String(h)), machine_id: machineId, started_at: iso(t + h * HOUR),
    ended_at: iso(t + h * HOUR + minutes * 60_000), minutes, reason_code: code,
    reason_text: code === "E-300" ? "Low air pressure" : "Capper jam",
  });
  return [at(-12 * 24, "E-104"), at(-3 * 24, "E-104", 8), at(3, "E-104"), at(9, "E-104", 22), at(26, "E-300", 6),
    at(50, "E-104", 15), at(75, "E-104", 9)];
}

export function mockTimeline(machineId: string, machineName: string, scenario: MockScenario = "data",
  scope: "machine" | "line" = "machine"): Timeline {
  const end = Date.now();
  const start = end - 30 * DAY;
  const versions = mockVersions(machineId, scenario).reverse();
  const diff = mockDiff(machineId);
  const tv: TimelineVersion[] = versions.map((v, i) => ({
    ...v, machine_name: machineName, previous_version_id: i ? versions[i - 1].id : null,
    change_id: i ? diff.change_id : null, change_counts: i ? diff.counts : {},
    fault_rate: i
      ? { status: "rose", window_hours: 144, before_count: 1, after_count: 5, before_minutes: 8, after_minutes: 64,
          new_codes: ["E-300"], message: "Fault rate rose after this version: 1 stops before, 5 after (144.0 h each side).",
          rule: "PLC-CHANGE-FR-1" }
      : { status: "no_change", window_hours: 168, before_count: 0, after_count: 1, before_minutes: 0, after_minutes: 12,
          new_codes: ["E-104"], message: "No clear change.", rule: "PLC-CHANGE-FR-1" },
  }));
  const evs = scenario === "empty" ? [] : events(machineId).filter((e) => Date.parse(e.started_at) >= start);
  const extra = scope === "line" ? [{ id: stableId("labeller", machineId), name: "Labeller 2" }] : [];
  return {
    scope, line_id: stableId("line", machineId), machine_id: scope === "machine" ? machineId : null,
    machines: [{ id: machineId, name: machineName }, ...extra], start: iso(start), end: iso(end), versions: tv,
    events: evs,
    incidents: scenario === "empty" ? [] : [{
      id: stableId("plc-incident", machineId), machine_id: machineId, title: "Capper jams since Tuesday", status: "open",
      fault_code: "E-104", started_at: iso(anchor() + 27 * HOUR),
    }],
    flagged: tv.filter((v) => v.fault_rate?.status === "rose").map((v) => v.id),
    rule: {
      key: "PLC-CHANGE-FR-1",
      text: "Unplanned stops of the machine are counted in two equal windows either side of the version's import time "
        + "(at most 7 days, cut at the previous and next versions and at now). The fault rate 'rose' when the window "
        + "after has at least 3 stops and at least 2x as many as before; it 'fell' when the window before had at least "
        + "3 and the window after at most half as many. Windows shorter than 1 day are 'too soon'. A count, not proof of cause.",
      source: "Product rule PLC-CHANGE-FR-1 (brief 97): fixed thresholds, deterministic, no AI",
    },
    read_only_note: diff.read_only_note,
  };
}

export function mockImport(machineId: string, filename: string): ImportResult {
  const [v2, v1] = mockVersions(machineId);
  return {
    version: { ...v2, id: stableId("plc-upload", machineId, filename), filename, source: "upload", imported_at: new Date().toISOString() },
    created: true, previous_version_id: v1.id, change: { id: stableId("plc-change", machineId), counts: MOCK_DIFF_BODY.counts },
    message: "New version imported. Compared with the previous version. (Demo data: nothing was stored.)",
  };
}

export function mockAttach(machineId: string, changeId: string, target: { incident_id?: string; problem_report_id?: string }): AttachResult {
  return {
    link: { id: stableId("plc-link", changeId, target.incident_id ?? target.problem_report_id ?? ""), change_id: changeId,
      incident_id: target.incident_id ?? null, problem_report_id: target.problem_report_id ?? null, note: null,
      created_at: new Date().toISOString() },
    created: true, incident_event_added: !!target.incident_id,
    url: `/machines/${encodeURIComponent(machineId)}/changes?change=${encodeURIComponent(changeId)}`,
  };
}

export function mockSummary(changeId: string): DiffSummary {
  return {
    change_id: changeId, label: "AI summary · needs review", ai_status: "ok",
    summary: "The overtorque fault now also needs the capper running (MainProgram/Faults rung 3). The jam timer preset "
      + "went from 3000 to 1500 ms, so a missing cap is flagged as a jam twice as fast, and the jam now sets HMI alarm "
      + "bit 14 instead of 12 (MainProgram/Faults rung 5). The jam code no longer goes to the HMI alarm word "
      + "(MainProgram/Faults rung 9 removed); low air pressure now sets alarm bit 13.",
    highlights: ["preset Jam_Tmr.PRE: 3000 -> 1500", "setpoint Torque_Limit: 12.5 -> 15.0",
      "I/O address Cap_Eye: Local:1:I.Data.5 -> Local:1:I.Data.6", "module DI_Slot4 added"],
    citations: ["MainProgram/Faults rung 3", "MainProgram/Faults rung 5", "MainProgram/Faults rung 9 (removed)"],
    read_only_note: "Read-only: this compares exported program files. Any change to the PLC goes through your site's "
      + "management-of-change process, never from this page.",
    dropped: 0,
  };
}
