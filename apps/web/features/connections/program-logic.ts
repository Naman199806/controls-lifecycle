/** Pure helpers for the one-screen mapping review (brief 281). Unit-tested in program-logic.test.ts. */
import type { CheckStatus, MachineChecks, MapItem, ProgramCandidate, ProgramRole, ProgramSuggestions, SignalRole } from "./types";

export const PROGRAM_ROLES: { role: ProgramRole; label: string; hint: string }[] = [
  { role: "run_state", label: "Running state", hint: "On while the machine is producing" },
  { role: "good_count", label: "Part count", hint: "A count that only goes up" },
  { role: "fault_code", label: "Fault code or word", hint: "The number or bits that say why it stopped" },
  { role: "cycle_complete", label: "Cycle complete", hint: "A short pulse at the end of each cycle" },
  { role: "e_stop", label: "E-stop", hint: "The emergency stop circuit" },
];

/** Roles the existing signal-map API stores today; the others go to the collector's own map file. */
export const API_ROLES: ReadonlySet<ProgramRole> = new Set<ProgramRole>(["run_state", "good_count", "fault_code"]);

export interface ReviewRow {
  key: string;                    // machine|role
  machine: string;                // name in the program
  machine_id: string;             // "" = not tied to an installed-base machine yet
  machine_name: string | null;
  role: ProgramRole;
  candidates: ProgramCandidate[]; // best first
  choice: string;                 // chosen address, "" = none
  include: boolean;
  ideal_cycle_seconds: string;
}

export function roleText(role: string): string {
  return PROGRAM_ROLES.find((r) => r.role === role)?.label ?? role;
}

/** One row per machine and role that has a candidate. The best candidate is picked but NOT yet accepted. */
export function reviewRows(s: ProgramSuggestions): ReviewRow[] {
  const rows: ReviewRow[] = [];
  for (const m of s.machines) {
    for (const p of PROGRAM_ROLES) {
      const c = m.roles[p.role] ?? [];
      if (!c.length) continue;
      rows.push({ key: `${m.machine}|${p.role}`, machine: m.machine, machine_id: m.machine_id ?? "",
        machine_name: m.machine_name, role: p.role, candidates: c, choice: c[0].address, include: false,
        ideal_cycle_seconds: "" });
    }
  }
  return rows;
}

export const chosen = (r: ReviewRow): ProgramCandidate | undefined => r.candidates.find((c) => c.address === r.choice);

/** "Accept all": every row with a candidate is included, except rows a live check flagged. */
export function acceptAll(rows: ReviewRow[], checks: MachineChecks | null = null): ReviewRow[] {
  return rows.map((r) => ({ ...r, include: !!chosen(r) && statusOf(checks, r) !== "flagged" }));
}

export function statusOf(checks: MachineChecks | null, r: Pick<ReviewRow, "machine" | "role">): CheckStatus | null {
  return checks?.[r.machine]?.roles[r.role]?.status ?? null;
}

export const CHECK_TEXT: Record<CheckStatus, { label: string; tone: "success" | "accent" | "neutral" | "danger" }> = {
  confirmed: { label: "Confirmed live", tone: "success" },
  flagged: { label: "Contradicts live values", tone: "danger" },
  insufficient: { label: "Keep watching", tone: "neutral" },
  no_data: { label: "No values read", tone: "accent" },
};

/** What blocks saving, in plain words. Flagged rows must be fixed or unticked: they never ride along silently. */
export function reviewProblems(rows: ReviewRow[], checks: MachineChecks | null = null): string[] {
  const used = rows.filter((r) => r.include);
  const out: string[] = [];
  if (!used.length) return ["Tick at least one row, or press Accept all."];
  const seen = new Map<string, string>();
  for (const r of used) {
    const who = `${r.machine} ${roleText(r.role).toLowerCase()}`;
    if (!chosen(r)) { out.push(`${who}: pick a tag or untick it.`); continue; }
    if (statusOf(checks, r) === "flagged") out.push(`${who}: the live values contradict this tag. Pick another or untick it.`);
    if (!r.machine_id) out.push(`${who}: tie ${r.machine} to a machine in your plant.`);
    const dup = seen.get(r.choice);
    if (dup) out.push(`${who}: ${chosen(r)!.tag} is already used for ${dup}.`);
    seen.set(r.choice, who);
    if (r.role === "good_count" && !(Number(r.ideal_cycle_seconds) > 0)) out.push(`${who}: enter the ideal cycle time in seconds.`);
  }
  return out;
}

/** Items for the existing signal-map API (only the roles it stores). */
export function toMapItems(rows: ReviewRow[]): MapItem[] {
  return rows.filter((r) => r.include && chosen(r) && r.machine_id && API_ROLES.has(r.role)).map((r) => ({
    address: r.choice, machine_id: r.machine_id, machine_name: r.machine_name, role: r.role as SignalRole,
    params: r.role === "good_count" ? { ideal_cycle_seconds: Number(r.ideal_cycle_seconds) } : {},
  }));
}

const q = (s: string) => `"${s.replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/[\r\n]/g, " ")}"`;

/** The collector's signal-map.toml (set `signal_map_file` in the connection config). Addresses to READ only. */
export function toSignalMapToml(rows: ReviewRow[]): string {
  const out = ["# Signal map saved from the mapping review. Addresses to READ; nothing here writes to a controller.\n"];
  for (const r of rows.filter((x) => x.include && chosen(x))) {
    const c = chosen(r)!;
    out.push("\n[[signal]]\n", `address = ${q(c.address)}\n`);
    if (r.machine_id) out.push(`machine_id = ${q(r.machine_id)}\n`);
    out.push(`machine_name = ${q(r.machine_name ?? r.machine)}\n`, `role = ${q(r.role)}\n`);
    if (r.role === "e_stop" && c.polarity) out.push(`polarity = ${q(c.polarity)}\n`);
    if (r.role === "good_count" && Number(r.ideal_cycle_seconds) > 0) out.push(`ideal_cycle_seconds = ${Number(r.ideal_cycle_seconds)}\n`);
  }
  return out.join("");
}

export function evidenceLines(c: ProgramCandidate): string[] {
  return c.evidence.map((e) => `${e.text} (${e.source})`);
}

export function summary(rows: ReviewRow[]): { suggested: number; included: number; machines: number } {
  return { suggested: rows.length, included: rows.filter((r) => r.include).length, machines: new Set(rows.map((r) => r.machine)).size };
}
