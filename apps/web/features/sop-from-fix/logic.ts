/** SOP from a proven fix (brief 158), pure: how a candidate reads on Line main. The rule itself runs on the API
 *  (sop_from_fix.repeat_fix.v1); the web never decides what is a candidate, it only shows it. Unit-tested. */
import type { Candidate, CandidateFix, DraftOut } from "./types";

const DAY_MS = 86_400_000;

/** "with part VC-40" or "the same way (confirmed summary)". */
export function wayLabel(c: Pick<Candidate, "way" | "way_value">): string {
  return c.way === "part" ? `with part ${c.way_value}` : "the same way (confirmed summary)";
}

/** "Fixed 3 times with part VC-40 in 6 months". */
export function headline(c: Candidate, windowDays = 183): string {
  return `Fixed ${c.count} times ${wayLabel(c)} in ${Math.round(windowDays / 30.5)} months`;
}

/** "typically 40 min", or null when no fix recorded its time. */
export function typicalLabel(minutes: number | null): string | null {
  if (minutes == null || minutes < 0) return null;
  if (minutes < 60) return `typically ${minutes} min`;
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return `typically ${h} h${m ? ` ${m} min` : ""}`;
}

/** "today", "yesterday", "12 days ago", or the date for older ones. */
export function agoLabel(iso: string, now: Date = new Date()): string {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  const days = Math.floor((now.getTime() - t) / DAY_MS);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 60) return `${days} days ago`;
  return new Date(t).toISOString().slice(0, 10);
}

/** "Incident" / "Work order" and the date, for a fix the draft will cite. */
export function fixLabel(f: CandidateFix): string {
  return `${f.source === "incident" ? "Incident" : "Work order"} · ${f.fixed_at.slice(0, 10)}${f.minutes != null ? ` · ${f.minutes} min` : ""}`;
}

/** One machine's candidates (its Line main entry), or all of them; most fixes first, then the most recent. */
export function forMachine(items: Candidate[], machineId?: string | null): Candidate[] {
  return items.filter((c) => !machineId || c.machine_id === machineId)
    .sort((a, b) => b.count - a.count || b.last_at.localeCompare(a.last_at) || a.fault_code.localeCompare(b.fault_code));
}

/** A stable key per machine and fault (the API allows one SOP draft for each). */
export function candidateKey(c: Pick<Candidate, "machine_id" | "fault_code">): string {
  return `${c.machine_id}:${c.fault_code.toUpperCase().replace(/[^A-Z0-9]/g, "")}`;
}

/** What the draft got, in one sentence for the status line after "Make this an SOP". */
export function draftedLine(d: DraftOut): string {
  const bits = [`Draft ready: ${d.steps} step${d.steps === 1 ? "" : "s"} from ${d.cited_fixes} fixes`];
  if (d.has_loto) bits.push("LOTO procedure first");
  if (d.dropped) bits.push(`${d.dropped} uncited or unsafe line${d.dropped === 1 ? "" : "s"} left out`);
  return `${bits.join(", ")}. An engineer edits and approves it before it is live.`;
}
