/**
 * Offline stand-in for the fault-trace API (mock mode: no NEXT_PUBLIC_INGEST_URL). Synthetic data only: it
 * mirrors packages/parser/tests/fixtures/trace_capper_faults.L5X as rules.fault_trace reads it.
 * `?mock=nolive|stale|error|loading|not_imported` on the page shows the other states; code E-200 is ambiguous.
 */
import type {
  Condition, Effect, Explanation, FaultTrace, Freshness, Operand, PartAvailability, RungNode, RungTrace, WatchResult,
} from "./types";
import { mockDeviceId } from "../../lib/mock-ids";

export type MockScenario = "data" | "nolive" | "stale" | "error" | "loading" | "not_imported";

export function scenarioFrom(value: string | null | undefined): MockScenario {
  const all: MockScenario[] = ["nolive", "stale", "error", "loading", "not_imported"];
  return all.includes(value as MockScenario) ? (value as MockScenario) : "data";
}

type Live = { value: number; age: number } | null;

function op(text: string, extra: Partial<Operand> = {}, live: Live = null, mode: MockScenario = "data"): Operand {
  const base: Operand = {
    text, tag: text, member: "", member_note: null, description: null, data_type: "BOOL", alias_chain: [], address: null,
    module: null, module_description: null, catalog_number: null, vendor: null, slot: null, preset: null, literal: null,
    system: false, value: null, value_ts: null, freshness: "not_live", ...extra,
  };
  if (mode === "nolive" || mode === "not_imported") return base;
  if (!live) return { ...base, freshness: "missing" };
  const age = mode === "stale" && base.address ? live.age + 40 : live.age;
  const freshness: Freshness = age > 30 ? "stale" : "current";
  return { ...base, value: live.value, value_ts: new Date(Date.now() - age * 1000).toISOString(), freshness };
}

const DI = { module: "DI_Slot1", module_description: "Capper inputs", catalog_number: "1756-IB16", vendor: "Rockwell Automation", slot: 1 };

function cond(id: number, mnemonic: string, kind: Condition["kind"], o: Operand, note: string | null = null): Condition {
  let passes: boolean | null = null;
  if (o.freshness === "current" && o.value != null && kind !== "one_shot") passes = mnemonic === "XIO" ? o.value === 0 : o.value !== 0;
  const effect: Effect = o.freshness === "stale" && passes == null ? "stale" : passes === true ? "causing" : passes === false ? "blocking" : "unknown";
  return { instr_id: id, mnemonic, kind, negated: mnemonic === "XIO", operands: [o], text: `${mnemonic} ${o.text}`, passes, effect, note };
}

function instr(id: number, mnemonic: string, role: RungNode["role"], operands: Operand[], passes: boolean | null = null): RungNode {
  return { kind: "instr", id, mnemonic, operands, legs: [], role, passes };
}

function and(...xs: (boolean | null)[]): boolean | null {
  if (xs.some((x) => x === false)) return false;
  return xs.some((x) => x == null) ? null : true;
}

export function mockTrace(machineId: string, machineName: string, code: string, mode: MockScenario = "data", tag?: string | null): FaultTrace {
  const connected = mode === "data" || mode === "stale";
  const live = (value: number, age = 2): Live => ({ value, age });
  const base = {
    policy_version: "fault-trace-1.0.0",
    sources: ["Fault trace policy fault-trace-1.0.0 (packages/rules/src/rules/fault_trace.py)",
      "Rockwell Automation, Logix 5000 Controllers General Instructions Reference Manual (publication 1756-RM003)"],
    fault_code: code, controller: "Capper_Cell", machine_id: machineId, machine_name: machineName, formats: ["l5x"],
    alarm_map_available: false, readers: [], parts: [], part_links: [], setters: [], resetters: [], upstream: [], matches: [],
    tag: null, tag_view: null, fault_active: null, watch_tags: [], snapshot: {}, message: "",
    live: { connected, evaluated_at: new Date().toISOString(), stale_after_s: 30, current: 0, stale: 0, missing: 0 },
    read_only_note: "Read-only: values come from the collector's read-only subscription. Nothing here writes to the PLC.",
  };
  if (mode === "not_imported") {
    return { ...base, status: "logic_not_imported", formats: ["aml"], controller: null,
      message: "The AML export from TIA Portal holds hardware only, no program logic. A TIA Openness logic export (blocks as SimaticML XML) is needed and is not read yet." };
  }
  const norm = code.replace(/[^0-9a-z]/gi, "").toLowerCase();
  if (norm === "e200" && !tag) {
    return { ...base, status: "ambiguous",
      message: "E-200 matches 2 tags equally well. Pick the one the HMI shows; nothing was chosen for you.",
      matches: [
        { tag: "Flt_Guard", method: "tag_description", evidence: "Tag description: 'Guard door open, alarm E-200'", rank: 2, citation: null, also: [] },
        { tag: "Flt_Guard_Latched", method: "tag_description", evidence: "Tag description: 'E-200 guard open (latched for HMI)'", rank: 2, citation: null, also: [] },
      ] };
  }
  if (norm !== "e104") {
    return { ...base, status: "no_match",
      message: `No tag, description, comment or alarm map entry in Capper_Cell mentions ${code}. Import the HMI alarm map or pick the tag by hand.` };
  }

  const running = op("Capper_Running", { ...DI, description: "Capper motor running aux contact", address: "Local:1:I.Data.2", alias_chain: ["Capper_Running"] }, live(1), mode);
  const cap = op("Cap_Present", { ...DI, description: "Cap present (alias of photo eye)", address: "Local:1:I.Data.5", alias_chain: ["Cap_Present", "Cap_Eye"] }, live(0), mode);
  const timer = op("Jam_Tmr", { data_type: "TIMER", description: "Capper jam timer", preset: 3000 }, null, "nolive");
  const dn = op("Jam_Tmr.DN", { tag: "Jam_Tmr", member: ".DN", member_note: "done bit", data_type: "TIMER", description: "Capper jam timer", preset: 3000 }, live(1), mode);
  const ons = op("Jam_ONS", {}, null, "nolive");
  const fault = op("Flt_Capper_Jam", { description: "E-104 Capper jam" }, live(1), mode);
  const reset = op("Reset_PB", { ...DI, description: "Fault reset pushbutton", address: "Local:1:I.Data.7", alias_chain: ["Reset_PB"] }, live(0), mode);

  const c0 = [cond(0, "XIC", "contact", running), cond(1, "XIO", "contact", cap)];
  const e0 = and(...c0.map((c) => c.passes));
  const rung0: RungTrace = {
    citation: "MainProgram/Faults rung 0", program: "MainProgram", routine: "Faults", kind: "rung", number: 0,
    comment: "Jam timer: capper running with no cap at the chute for 3 s", text: "XIC(Capper_Running)XIO(Cap_Present)TON(Jam_Tmr,?,?);",
    role: "writes", instruction: "TON", operand: "Jam_Tmr", feeds: "Jam_Tmr.DN", depth: 1, evaluable: true, note: null, energized: e0,
    tree: [instr(0, "XIC", "condition", [running], c0[0].passes), instr(1, "XIO", "condition", [cap], c0[1].passes),
      instr(2, "TON", "target", [timer, op("?", { tag: null }, null, "nolive"), op("?", { tag: null }, null, "nolive")])],
    conditions: c0,
  };
  const c1 = [cond(0, "XIC", "timer_bit", dn),
    cond(1, "ONS", "one_shot", ons, "One-shot: true for one scan when the conditions before it turn on; passes power in this evaluation.")];
  const rung1: RungTrace = {
    citation: "MainProgram/Faults rung 1", program: "MainProgram", routine: "Faults", kind: "rung", number: 1,
    comment: "E-104 Capper jam", text: "XIC(Jam_Tmr.DN)ONS(Jam_ONS)OTL(Flt_Capper_Jam);", role: "sets", instruction: "OTL",
    operand: "Flt_Capper_Jam", feeds: null, depth: 0, evaluable: true, energized: c1[0].passes,
    note: "Contains a one-shot: energized means the conditions before it are true.",
    tree: [instr(0, "XIC", "condition", [dn], c1[0].passes), instr(1, "ONS", "condition", [ons]), instr(2, "OTL", "target", [fault])],
    conditions: c1,
  };
  const c2 = [cond(0, "XIC", "contact", reset)];
  const rung2: RungTrace = {
    citation: "MainProgram/Faults rung 2", program: "MainProgram", routine: "Faults", kind: "rung", number: 2, comment: null,
    text: "XIC(Reset_PB)OTU(Flt_Capper_Jam);", role: "resets", instruction: "OTU", operand: "Flt_Capper_Jam", feeds: null, depth: 0,
    evaluable: true, note: null, energized: c2[0].passes,
    tree: [instr(0, "XIC", "condition", [reset], c2[0].passes), instr(1, "OTU", "target", [fault])], conditions: c2,
  };
  const ops = [running, cap, dn, fault];
  const effect = c0[1].effect;
  return {
    ...base, status: "ok", tag: "Flt_Capper_Jam", tag_view: fault,
    fault_active: fault.freshness === "current" ? fault.value !== 0 : null,
    matches: [{ tag: "Flt_Capper_Jam", method: "tag_description", evidence: "Tag description: 'E-104 Capper jam'", rank: 2, citation: null, also: ["rung_comment"] }],
    setters: [rung1], resetters: [rung2], upstream: [rung0],
    readers: [
      { citation: "MainProgram/Faults rung 4", role: "reads", instruction: "XIC", operand: "Flt_Capper_Jam", comment: null },
      { citation: "MainProgram/Faults rung 5", role: "reads", instruction: "XIC", operand: "Flt_Capper_Jam", comment: null },
      { citation: "MainProgram/Faults rung 9", role: "reads", instruction: "XIC", operand: "Flt_Capper_Jam", comment: null },
      { citation: "MainProgram/Hmi line 1", role: "reads", instruction: null, operand: "Flt_Capper_Jam", comment: null },
    ],
    parts: [{ module: "DI_Slot1", catalog_number: "1756-IB16", vendor: "Rockwell Automation", slot: 1, module_description: "Capper inputs",
      addresses: ["Local:1:I.Data.2", "Local:1:I.Data.5"], tags: ["Capper_Running", "Cap_Present"], effect }],
    part_links: [{ module: "DI_Slot1", catalog_number: "1756-IB16", vendor: "Rockwell Automation", device_id: mockDeviceId(machineId, "DI_Slot1"), effect }],
    watch_tags: ["Flt_Capper_Jam", "Jam_Tmr.DN", "Jam_ONS", "Capper_Running", "Cap_Present"],
    live: { ...base.live,
      current: ops.filter((o) => o.freshness === "current").length,
      stale: ops.filter((o) => o.freshness === "stale").length,
      missing: ops.filter((o) => o.freshness === "missing").length },
  };
}

export function mockWatch(machineId: string, t: FaultTrace): WatchResult {
  return { machine_id: machineId, available: true, reason: "fault_trace", ttl_minutes: 60, tags: t.watch_tags,
    expires_at: new Date(Date.now() + 60 * 60_000).toISOString(),
    message: `The collector will read ${t.watch_tags.length} tags for 60 minutes (read-only).` };
}

export function mockExplain(machineId: string, t: FaultTrace): Explanation {
  const live = t.live.connected && t.live.current > 0;
  return {
    machine_id: machineId, fault_code: t.fault_code, tag: t.tag, label: "AI suggestion · needs review", ai_status: "ok",
    summary: "E-104 latches on when the capper jam timer Jam_Tmr finishes (MainProgram/Faults rung 1). The timer runs while the capper motor is running and no cap is seen at the chute by photo eye PE-101 for 3 s (MainProgram/Faults rung 0). It stays on until the reset pushbutton is pressed (MainProgram/Faults rung 2).",
    right_now: live ? "Right now the capper is running and Cap_Present is off, so XIO Cap_Present is true and the jam timer is done."
      : "No live values: connect a collector to see which condition is true or false right now.",
    checks: ["After lockout, look at photo eye PE-101 on the cap chute: lens dirty, misaligned or blocked?",
      "Check the cap chute and sorter for a jam or an empty hopper.",
      "Watch input Local:1:I.Data.5 (DI_Slot1, 1756-IB16) LED while a cap passes the eye."],
    citations: ["MainProgram/Faults rung 1", "MainProgram/Faults rung 0"],
    safety: [
      { key: "loto", text: "Lockout/tagout before any hands-on check: isolate and lock out every energy source (electrical, pneumatic, hydraulic, mechanical) and verify zero energy before you touch the machine.", source: "OSHA 29 CFR 1910.147" },
      { key: "read_only", text: "Never force I/O, toggle bits, jumper inputs, bypass guards or interlocks, or edit the program online to clear a fault. Find why the condition is false and fix that; logic changes go through your site's change process.", source: "OSHA 29 CFR 1910.212; ISO 13849-1; product rule: read-only toward plant systems" },
    ],
    dropped: 0,
  };
}

export const MOCK_AVAILABILITY: PartAvailability[] = [{
  catalog_number: "1756-IB16", on_shelf_total: 2, summary: "2 in Main stores (bin E-04)",
  lifecycle: { status: "active_mature", label: "Active Mature", source_url: "https://lifecycle.example/1756-IB16" },
}];
