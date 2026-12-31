/** Sample data for the offline build (no API configured). Invented, and labelled "Sample data" on the card. */
import { sampleNotRead } from "../parts-read/sample";
import type { MachineSummary } from "./types";

const ago = (now: number, seconds: number) => new Date(now - seconds * 1000).toISOString();

export function sampleSummary(machineId: string, name: string, part: "first" | "later", now = Date.now()): MachineSummary {
  const head = (source: string, seconds: number) => ({ source, as_of: ago(now, seconds), age_seconds: seconds });
  const base = { machine_id: machineId, role: "engineer" as const, as_of: ago(now, 0) };
  if (part === "later") {
    return {
      ...base, later: [],
      sections: {
        oee_trend: {
          ...head("Production counts and stop log", 3600),
          days: [0.71, 0.68, 0.74].map((oee, i) => ({ day: ago(now, (2 - i) * 86_400).slice(0, 10), oee })),
        },
        losses: {
          ...head("Stop log, unplanned stops", 3600), days: 7,
          items: [{ reason: "F-231 Infeed jam", minutes: 142, stops: 9 }, { reason: "Changeover overrun", minutes: 65, stops: 3 }],
        },
      },
    };
  }
  const stopped = machineId === "mach-filler";
  return {
    ...base, later: ["oee_trend", "losses"],
    sections: {
      identity: {
        ...head("CMMS asset import", 30 * 86_400), name, line_name: "Sample line", make: "Sample OEM", model: "SX-200",
        serial_number: "SN-0042", asset_number: "AS-1001",
      },
      live: {
        ...head("PLC tags and production counts", 20), state: stopped ? "faulted" : "running",
        state_label: stopped ? "Faulted" : "Running", since: ago(now, 720), stale: false, speed: stopped ? 0 : 118,
        speed_unit: "bpm", good_today: 18_420, scrap_today: 212, oee_today: 0.714,
        parts_not_read: sampleNotRead(ago(now, 7200).slice(0, 10), "05"),
      },
      stop: {
        ...head("Live stop log", stopped ? 720 : 0), active: stopped, state: stopped ? "faulted" : "running",
        since: stopped ? ago(now, 720) : null, minutes: stopped ? 12 : null, reason_code: stopped ? "F-231" : null,
        reason_text: stopped ? "Infeed jam" : null, fault_code: stopped ? "F-231" : null,
      },
      what_to_do: {
        ...head("Fixes confirmed by people", 5 * 86_400), fault_code: stopped ? "F-231" : null,
        fix: stopped ? "Cleared the infeed starwheel and reset the guide rail to the mark." : null,
        fix_source: stopped ? "job_note" : null, note: stopped ? null : "The machine is not stopped.",
      },
      data_points: {
        ...head("Mapped PLC tags", 20),
        points: [
          { name: "Line.Speed", role: "speed", value: stopped ? "0" : "118", unit: "bpm", at: ago(now, 20) },
          { name: "Line.Good", role: "good_count", value: "1842200", unit: null, at: ago(now, 20) },
        ],
      },
      alarms: {
        ...head("HMI alarm events and robot alarm exports", 720),
        active: stopped ? [{ code: "F-231", text: "Infeed jam", origin: "hmi", severity: "500", raised_at: ago(now, 720) }] : [],
        recent: [...(stopped ? [{ code: "F-231", text: "Infeed jam", origin: "hmi" as const, severity: "500", raised_at: ago(now, 720) }] : []),
          { code: "A-12", text: "Guard door open", origin: "hmi", raised_at: ago(now, 7200), cleared_at: ago(now, 7100) }],
      },
      controls: {
        ...head("Controller project files and parts library", 14 * 86_400),
        modules: [{ catalog_number: "1756-L83E", name: "PLC", firmware: "33.11", slot: 0, is_controller: true, lifecycle: "unknown" }],
      },
      maintenance: {
        ...head("Work orders and PM plan", 86_400), open_count: 1,
        open: [{ id: "wo-1", number: "WO-4471", description: "Replace infeed guide rail", type: "corrective", opened_at: ago(now, 86_400) }],
        next_pm: { title: "Grease starwheel bearing", due_at: ago(now, -6 * 86_400), interval_days: 30 },
        last_fix: { text: "Replaced the photo-eye bracket", source: "work_order", at: ago(now, 9 * 86_400) },
      },
      spares: {
        ...head("Machine parts list and storeroom counts", 3 * 86_400),
        items: [{ catalog_number: "BRG-6204", description: "Starwheel bearing", installed: 2, on_hand: 1, min_qty: 4, below_min: true }],
      },
      documents: {
        ...head("Machine record", 60 * 86_400), fault_code_count: 1,
        documents: [{ title: "Operator manual", kind: "manual", reference: "Cabinet 3" }],
        fault_codes: [{ code: "F-231", meaning: "Infeed jam", usual_fix: "Check the starwheel" }],
      },
      process: {
        ...head("Process data against spec limits", 300),
        parameters: [{ name: "Fill weight", unit: "g", value: 501.2, lsl: 495, usl: 505, in_spec: true }],
      },
    },
  };
}
