/** Pure helpers for the fault-trace screen (unit-tested in logic.test.ts). No API calls here. */
import type { Condition, Effect, FaultTrace, Freshness, MatchMethod, Operand, RungTrace } from "./types";

export const POLL_MS = 5000;
export const AI_LABEL = "AI suggestion · needs review";

export const METHOD_LABEL: Record<MatchMethod, string> = {
  alarm_map: "HMI alarm map",
  tag_description: "Tag description",
  rung_comment: "Rung comment",
  tag_name: "Tag name",
  fault_text: "Fault meaning",
  array_index: "Alarm array index",
};

export const EFFECT_LABEL: Record<Effect, string> = {
  causing: "True · passing",
  blocking: "False · blocking",
  stale: "Stale value",
  unknown: "No live value",
};

export const EFFECT_TONE: Record<Effect, "danger" | "info" | "neutral"> = {
  causing: "danger",
  blocking: "info",
  stale: "neutral",
  unknown: "neutral",
};

export const ROLE_LABEL: Record<string, string> = {
  sets: "Turns it on",
  writes: "Writes it",
  resets: "Turns it off",
  reads: "Reads it",
};

/** Logic-export guidance per vendor, same words as rules.fault_trace.LOGIC_EXPORT_HELP. */
export const EXPORT_HELP: { vendor: string; formats: string[]; text: string }[] = [
  { vendor: "Rockwell Automation", formats: ["l5x"],
    text: "Export the whole controller from Studio 5000 Logix Designer as an L5X (File > Save As > L5X) and upload it to this machine. The ACD file is not read." },
  { vendor: "Siemens", formats: ["aml"],
    text: "The AML export from TIA Portal holds hardware only, no program logic. A TIA Openness logic export (blocks as SimaticML XML) is needed and is not read yet." },
  { vendor: "Mitsubishi Electric", formats: ["gxworks_csv"],
    text: "The GX Works CSV export lists devices only: it has no program logic, so faults cannot be traced to ladder yet." },
];

/** The vendors whose files this machine has, first; then the rest. */
export function exportHelp(formats: string[]) {
  const have = new Set(formats.map((f) => f.toLowerCase()));
  const mine = EXPORT_HELP.filter((h) => h.formats.some((f) => have.has(f)));
  return [...mine, ...EXPORT_HELP.filter((h) => !mine.includes(h))];
}

const COIL: Record<string, string> = { OTE: "( )", OTL: "(L)", OTU: "(U)" };
const CONTACT: Record<string, string> = { XIC: "] [", XIO: "]/[" };

/** Ladder symbol for contacts and coils; null means the instruction is drawn as a box. */
export function symbol(mnemonic: string | null): string | null {
  if (!mnemonic) return null;
  return CONTACT[mnemonic] ?? COIL[mnemonic] ?? null;
}

export function operandLabel(op: Operand): string {
  return op.tag ? `${op.tag}${op.member}` : op.text;
}

export function ioLine(op: Operand): string {
  return [op.address, op.module, op.catalog_number].filter(Boolean).join(" · ");
}

export function presetText(op: Operand): string | null {
  if (op.preset == null) return null;
  const t = (op.data_type ?? "").toUpperCase();
  return t.includes("TIMER") ? `Preset ${op.preset} ms` : `Preset ${op.preset}`;
}

export function ageSeconds(ts: string | null, now: number): number | null {
  if (!ts) return null;
  const t = Date.parse(ts);
  return Number.isNaN(t) ? null : Math.max(0, Math.round((now - t) / 1000));
}

export function ageText(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  return `${Math.round(seconds / 3600)} h`;
}

function fmtValue(v: number): string {
  return Number.isInteger(v) ? String(v) : v.toFixed(2);
}

/** The value line under an operand. Stale values say so; they are never shown as current. */
export function valueText(op: Operand, now: number): string | null {
  const age = ageSeconds(op.value_ts, now);
  const kinds: Record<Freshness, () => string | null> = {
    current: () => (op.value == null ? null : `= ${fmtValue(op.value)}${age != null ? ` · ${ageText(age)} ago` : ""}`),
    stale: () => `Stale: ${op.value == null ? "?" : fmtValue(op.value)}${age != null ? ` from ${ageText(age)} ago` : ""}`,
    missing: () => "No value yet",
    not_live: () => null,
    literal: () => null,
  };
  return kinds[op.freshness]();
}

export function energizedText(r: RungTrace): string {
  if (!r.evaluable) return "Not evaluated";
  if (r.energized === true) return "Rung true";
  if (r.energized === false) return "Rung false";
  return "Unknown";
}

export interface CheckRow { citation: string; condition: Condition; operand: Operand | null }

/** Every condition of the setter and upstream rungs, the ones a live value decides first. */
export function conditionRows(t: FaultTrace): CheckRow[] {
  const order: Record<Effect, number> = { causing: 0, blocking: 1, stale: 2, unknown: 3 };
  const rows = [...t.setters, ...t.upstream].flatMap((r) =>
    r.conditions.map((c) => ({ citation: r.citation, condition: c, operand: c.operands[0] ?? null })));
  return rows.map((r, i) => ({ r, i }))
    .sort((a, b) => order[a.r.condition.effect] - order[b.r.condition.effect] || a.i - b.i)
    .map((x) => x.r);
}

export function liveHeadline(t: FaultTrace): string {
  if (!t.live.connected) return "No collector connected: showing the logic only.";
  const bits = [`${t.live.current} current`];
  if (t.live.stale) bits.push(`${t.live.stale} stale (older than ${t.live.stale_after_s} s)`);
  if (t.live.missing) bits.push(`${t.live.missing} without a value yet`);
  return `Live values: ${bits.join(", ")}.`;
}

export function faultStateText(t: FaultTrace): string {
  if (t.fault_active === true) return "Fault bit is on";
  if (t.fault_active === false) return "Fault bit is off";
  return "Fault bit state unknown";
}

const enc = encodeURIComponent;

export function traceHref(machineId: string, code: string, tag?: string | null): string {
  const q = new URLSearchParams({ code });
  if (tag) q.set("tag", tag);
  return `/machines/${enc(machineId)}/fault-trace?${q.toString()}`;
}

export function troubleshootHref(machineId: string, code: string): string {
  return `/machines/${enc(machineId)}/troubleshoot?code=${enc(code)}`;
}

export function deviceHref(deviceId: string): string {
  return `/devices/${enc(deviceId)}`;
}

export function codeProblem(code: string): string | null {
  const c = code.trim();
  if (!c) return "Type the fault code the HMI shows.";
  if (c.length > 80) return "Fault codes are at most 80 characters.";
  return null;
}
