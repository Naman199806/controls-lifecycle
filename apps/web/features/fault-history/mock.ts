/** Demo data (offline only, labelled sample): synthetic fixes on the demo plant's machines. Nothing here is customer data. */
import { matchFixes, type DemoFix, type DemoSubject } from "./logic";
import type { FaultFix, FixStats, LastTime, RepeatFaults } from "./types";

const at = (d: string) => `${d}T08:00:00.000Z`;
const base = { rule: "machine_code" as const, why: "" };

export const DEMO_MODELS: Record<string, string> = { "mach-filler": "Stratix 5700", "mach-wrap": "Stratix 5700", "mach-press": "PowerFlex 755" };
/** The latest named fault of a machine, for a machine page (it has no fault of its own). */
export const DEMO_MACHINE_FAULT: Record<string, { faultCode: string | null; alarmText: string | null }> = {
  "mach-filler": { faultCode: "COMMLOSS", alarmText: null }, "mach-press": { faultCode: "F004", alarmText: null },
};

export const DEMO_FIXES: DemoFix[] = [
  { ...base, id: "fx-1", ticket_id: "demo-t-901", ticket_number: 901, title: "Filler bridge link drop", machine_id: "mach-filler", model: "Stratix 5700", fault_code: "COMMLOSS",
    alarm_text: null, cause: "Cracked patch cable at the switch port", fix_text: "Replaced the patch cable and reseated the connector", parts: ["Cat6 patch cable 2 m"], minutes: 35,
    fixed_by: "Dev Patel", fixed_at: at("2026-11-18"), href: "/tickets/demo-t-901" },
  { ...base, id: "fx-2", ticket_id: "demo-t-902", ticket_number: 902, title: "Wrapper switch comm loss", machine_id: "mach-wrap", model: "Stratix 5700", fault_code: "COMM-LOSS",
    alarm_text: null, cause: "Switch port set to a fixed speed", fix_text: "Set the port back to auto-negotiate", parts: [], minutes: 20,
    fixed_by: "Sam Okafor", fixed_at: at("2026-10-27"), href: "/tickets/demo-t-902" },
  { ...base, id: "fx-3", ticket_id: "demo-t-903", ticket_number: 903, title: "Filler link lost on nights", machine_id: "mach-filler", model: "Stratix 5700", fault_code: "COMMLOSS",
    alarm_text: "Ethernet link lost to remote rack", cause: "Loose M12 connector", fix_text: "Tightened and sealed the M12 connector", parts: [], minutes: 15,
    fixed_by: "Maria Gomez", fixed_at: at("2026-09-09"), href: "/tickets/demo-t-903" },
  { ...base, id: "fx-4", ticket_id: "demo-t-904", ticket_number: 904, title: "Press drive overtemperature", machine_id: "mach-press", model: "PowerFlex 755", fault_code: "F004",
    alarm_text: null, cause: "Heatsink fan seized", fix_text: "Replaced the heatsink fan", parts: ["22-FAN1"], minutes: 45, fixed_by: "Maria Gomez", fixed_at: at("2026-11-02"),
    href: "/tickets/demo-t-904" },
];

const KEY = "cl.fault-fix.v1";
type Saved = Record<string, FaultFix & { meta: DemoFix; skipped: boolean }>;
const read = (): Saved => { try { return JSON.parse(window.localStorage.getItem(KEY) ?? "{}") as Saved; } catch { return {}; } };
const write = (s: Saved) => { try { window.localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* storage off */ } };

export const savedFixes = (): DemoFix[] => Object.values(read()).filter((s) => !s.skipped).map((s) => s.meta);

export function mockLastTime(s: DemoSubject): LastTime {
  const machine = s.machineId ? DEMO_MACHINE_FAULT[s.machineId] : undefined;
  const subject: DemoSubject = { ...s, model: s.model ?? (s.machineId ? DEMO_MODELS[s.machineId] ?? null : null),
    faultCode: s.faultCode ?? (s.ticketId ? null : machine?.faultCode ?? null), alarmText: s.alarmText ?? (s.ticketId ? null : machine?.alarmText ?? null) };
  return { fault_code: subject.faultCode ?? null, alarm_text: subject.alarmText ?? null, items: matchFixes(subject, [...DEMO_FIXES, ...savedFixes()]) };
}

export interface TicketMeta { id: string; number: string; title: string; machineId: string | null; faultCode: string | null; alarmText: string | null }

export function mockGetFix(ticketId: string): FaultFix {
  const s = read()[ticketId];
  return s ? { ticket_id: ticketId, answered: s.skipped ? "skipped" : "fixed", cause: s.cause, fix_text: s.fix_text, parts: s.parts, minutes: s.minutes }
    : { ticket_id: ticketId, answered: null, cause: "", fix_text: "", parts: [], minutes: null };
}

export function mockSaveFix(t: TicketMeta, body: { your_name: string; cause: string; fix_text: string; parts: string[]; minutes: number | null } | null): FaultFix {
  const all = read();
  const prior = all[t.id];
  if (body === null && prior && !prior.skipped) return mockGetFix(t.id);       // a later skip never wipes an answer
  const n = Number(t.number.replace(/\D/g, "")) || 0;
  const meta: DemoFix = { ...base, id: `fx-${t.id}`, ticket_id: t.id, ticket_number: n, title: t.title, machine_id: t.machineId, model: t.machineId ? DEMO_MODELS[t.machineId] ?? null : null,
    fault_code: t.faultCode, alarm_text: t.alarmText, cause: body?.cause ?? "", fix_text: body?.fix_text ?? "", parts: body?.parts ?? [], minutes: body?.minutes ?? null,
    fixed_by: body?.your_name ?? "", fixed_at: new Date().toISOString(), href: `/tickets/${t.id}` };
  all[t.id] = { ticket_id: t.id, answered: body ? "fixed" : "skipped", cause: meta.cause, fix_text: meta.fix_text, parts: meta.parts, minutes: meta.minutes, meta, skipped: body === null };
  write(all);
  return mockGetFix(t.id);
}

export function mockStats(): FixStats {
  const all = Object.values(read());
  const written = all.filter((s) => !s.skipped).length, skipped = all.length - written;
  return { days: 30, closed: 6 + all.length, written: 5 + written, skipped: 1 + skipped, not_asked: 0 };
}

export const MOCK_REPEATS: RepeatFaults = {
  window_days: 30, lookback_days: 90, repeat_faults: 2, recurrences: 3,
  items: [
    { machine_id: "mach-filler", machine: "Filler PLC cell", fault_code: "COMMLOSS", alarm_text: null, times: 3, recurrences: 2, days_between: [9, 21], last_fix: "watching",
      last_occurred_at: at("2026-12-08"), tickets: [
        { id: "demo-t-903", label: "#903 Filler link lost on nights", href: "/tickets/demo-t-903", occurred_at: at("2026-11-16"), fixed_at: at("2026-11-18") },
        { id: "demo-t-901", label: "#901 Filler bridge link drop", href: "/tickets/demo-t-901", occurred_at: at("2026-11-27"), fixed_at: at("2026-11-28") },
        { id: "seed-2", label: "#1002 Filler ethernet bridge drops link", href: "/tickets/seed-2", occurred_at: at("2026-12-08"), fixed_at: at("2026-12-09") }] },
    { machine_id: "mach-press", machine: "Press 4", fault_code: "F004", alarm_text: null, times: 2, recurrences: 1, days_between: [12], last_fix: "unfixed", last_occurred_at: at("2026-12-12"),
      tickets: [{ id: "demo-t-904", label: "#904 Press drive overtemperature", href: "/tickets/demo-t-904", occurred_at: at("2026-11-01"), fixed_at: at("2026-11-02") },
        { id: "demo-t-905", label: "#905 Press drive F004 again", href: "/tickets/demo-t-905", occurred_at: at("2026-12-12"), fixed_at: null }] },
  ],
};
