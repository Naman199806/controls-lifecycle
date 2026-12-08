/** Pure helpers for the PLC changes screen (brief 97). No I/O; unit-tested in logic.test.ts. */
import type {
  FaultEvent, FaultRate, FaultRateStatus, PlcDiff, PlcVersion, RungChange, RungChangeKind, TagCategory, TagChange,
} from "./types";

const enc = encodeURIComponent;

export const CHANGE_LABEL: Record<RungChangeKind, string> = {
  added: "Added", removed: "Removed", changed: "Changed", comment: "Comment only", moved: "Moved",
};

export const CHANGE_TONE: Record<RungChangeKind, "success" | "danger" | "accent" | "neutral"> = {
  added: "success", removed: "danger", changed: "accent", comment: "neutral", moved: "neutral",
};

export const CATEGORY_LABEL: Record<TagCategory, string> = {
  preset: "Timer / counter preset", setpoint: "Setpoint", io: "I/O address", alarm: "Alarm", type: "Data type",
  tag: "Tag", comment: "Description", runtime: "Runtime value",
};

export const SOURCE_LABEL: Record<PlcVersion["source"], string> = {
  upload: "Uploaded", collector: "Collector re-upload", sync: "From an earlier import",
};

export const RATE_LABEL: Record<FaultRateStatus, string> = {
  rose: "Fault rate rose", fell: "Fault rate fell", no_change: "No clear change", too_soon: "Too soon to tell",
};

export const RATE_TONE: Record<FaultRateStatus, "danger" | "success" | "neutral" | "info"> = {
  rose: "danger", fell: "success", no_change: "neutral", too_soon: "info",
};

export const AI_LABEL = "AI summary · needs review";

/** Position of a time on [start, end] as a percentage, clamped to 0..100. */
export function pct(ts: string, start: string, end: string): number {
  const a = Date.parse(start), b = Date.parse(end), t = Date.parse(ts);
  if (!(b > a) || Number.isNaN(t)) return 0;
  return Math.min(100, Math.max(0, ((t - a) / (b - a)) * 100));
}

/** "v1", "v2" ... numbered oldest first, per machine. */
export function versionNumbers(versions: Pick<PlcVersion, "id" | "imported_at" | "machine_id">[]): Map<string, number> {
  const out = new Map<string, number>();
  const byMachine = new Map<string, typeof versions>();
  const seen = new Set<string>();
  for (const v of versions) {
    if (seen.has(v.id)) continue;                       // the same version from two lists counts once
    seen.add(v.id);
    byMachine.set(v.machine_id, [...(byMachine.get(v.machine_id) ?? []), v]);
  }
  for (const vs of byMachine.values()) {
    [...vs].sort((x, y) => Date.parse(x.imported_at) - Date.parse(y.imported_at) || x.id.localeCompare(y.id))
      .forEach((v, i) => out.set(v.id, i + 1));
  }
  return out;
}

function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** "3 rungs changed · 2 added · 1 removed · 4 tags · 3 I/O". Empty counts say so. */
export function countsLine(c: Record<string, number> | null | undefined): string {
  if (!c) return "Not compared yet";
  const parts: string[] = [];
  if (c.rungs_changed) parts.push(`${plural(c.rungs_changed, "rung")} changed`);
  if (c.rungs_added) parts.push(`${c.rungs_added} added`);
  if (c.rungs_removed) parts.push(`${c.rungs_removed} removed`);
  if (c.tags_changed) parts.push(plural(c.tags_changed, "tag"));
  if (c.io_changed) parts.push(`${c.io_changed} I/O`);
  if (c.alarm_bits_changed) parts.push(plural(c.alarm_bits_changed, "alarm bit"));
  return parts.length ? parts.join(" · ") : "No logic, tag or I/O changes";
}

export function noiseLine(noise: Record<string, number> | null | undefined): string | null {
  const n = noise ?? {};
  const parts: string[] = [];
  if (n.comment_only) parts.push(`${plural(n.comment_only, "comment-only edit")}`);
  if (n.reordered) parts.push(`${plural(n.reordered, "reordered rung")}`);
  if (n.runtime_values) parts.push(`${plural(n.runtime_values, "runtime value")}`);
  return parts.length ? `Hidden as noise: ${parts.join(", ")}.` : null;
}

function windowText(hours: number): string {
  if (hours >= 48 && hours % 24 === 0) return `${hours / 24} days`;
  return hours >= 48 ? `${Math.round(hours / 24)} days` : `${hours} h`;
}

/** "1 stop before, 5 after (7 days each side)". */
export function rateText(r: FaultRate): string {
  return `${plural(r.before_count, "stop")} before, ${r.after_count} after (${windowText(r.window_hours)} each side)`;
}

/** Rungs grouped by "Program / Routine", in the order the diff gives them. */
export function groupRungs(rungs: RungChange[]): { key: string; rungs: RungChange[] }[] {
  const out: { key: string; rungs: RungChange[] }[] = [];
  for (const r of rungs) {
    const key = `${r.program} / ${r.routine}`;
    const g = out.find((x) => x.key === key);
    if (g) g.rungs.push(r); else out.push({ key, rungs: [r] });
  }
  return out;
}

/** Tags that matter first: presets, setpoints, I/O, alarms, then the rest. */
export function sortTags(tags: TagChange[]): TagChange[] {
  const order: TagCategory[] = ["preset", "setpoint", "io", "alarm", "type", "tag", "comment", "runtime"];
  return [...tags].sort((a, b) => order.indexOf(a.category) - order.indexOf(b.category) || a.name.localeCompare(b.name));
}

export function fieldLabel(t: TagChange): string {
  if (t.field === "tag") return t.change === "added" ? "New tag" : "Tag removed";
  if (t.field === "value") return "Value";
  if (t.field === "alias_for") return "Alias for";
  if (t.field === "data_type") return "Data type";
  if (t.field === "description") return "Description";
  return `.${t.field}`;
}

/** Stops per day on [start, end), for the small bar strip under the timeline. */
export function dailyCounts(events: Pick<FaultEvent, "started_at">[], start: string, end: string): number[] {
  const a = Date.parse(start), b = Date.parse(end);
  const days = Math.max(1, Math.ceil((b - a) / 86_400_000));
  const out = new Array<number>(days).fill(0);
  for (const e of events) {
    const i = Math.floor((Date.parse(e.started_at) - a) / 86_400_000);
    if (i >= 0 && i < days) out[i] += 1;
  }
  return out;
}

export function changeHref(machineId: string, changeId: string): string {
  return `/machines/${enc(machineId)}/changes?change=${enc(changeId)}`;
}

export function incidentHref(incidentId: string): string {
  return `/incidents/${enc(incidentId)}`;
}

export function shortHash(sha: string): string {
  return sha.slice(0, 8);
}

export function diffTitle(d: Pick<PlcDiff, "from_version" | "to_version">, numbers: Map<string, number>): string {
  const a = numbers.get(d.from_version.id), b = numbers.get(d.to_version.id);
  return a && b ? `v${a} → v${b}` : "Compared versions";
}

/** Upload checks before sending: L5X only, size cap (same as the API). */
export const MAX_UPLOAD_MB = 30;
export function uploadProblem(file: { name: string; size: number } | null): string | null {
  if (!file) return "Choose an L5X export first.";
  if (!/\.l5x$/i.test(file.name)) return "Only Studio 5000 L5X exports can be compared (File > Save As > L5X).";
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) return `The file is larger than ${MAX_UPLOAD_MB} MB.`;
  return null;
}
