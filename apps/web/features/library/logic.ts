/** Pure helpers for the engineering library screens (brief 106). Nothing here decides AP, completeness or
 *  statistics: rules.fmea and rules.doe do that on the API; these only format what it returned. */
import type { Ap, DoeStudy, FmeaRow, LibraryKind, ParetoBar, RevStatus, Revision, Run, Section } from "./types";

export const KINDS: { key: LibraryKind; label: string }[] = [
  { key: "maintenance", label: "Maintenance" }, { key: "design", label: "Design" }, { key: "fixture", label: "Fixture" },
  { key: "drawing", label: "Drawing" }, { key: "fmea", label: "FMEA" }, { key: "doe", label: "DOE" },
  { key: "procedure", label: "Procedure" }, { key: "other", label: "Other" },
];
export const SECTION_TITLES: Record<Section, string> = {
  overview: "Overview", known_issues: "Known issues and fixes", settings: "Settings", tips: "Tips", contacts: "Contacts",
};
export const ACCEPT = ".pdf,.dwg,.dxf,.step,.stp,.igs,.iges,.stl,.xlsx,.xls,.csv,.docx,.doc,.txt,.md,.png,.jpg,.jpeg,.gif,.webp";

export const kindOptions = () => KINDS;
export const sectionTitle = (s: Section) => SECTION_TITLES[s];

export function formatBytes(n: number | null | undefined): string {
  if (n == null) return "—";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function parseTags(v: string): string[] {
  const out: string[] = [];
  for (const t of v.split(/[,;]/)) {
    const x = t.trim().toLowerCase().replace(/\s+/g, " ");
    if (x && !out.includes(x)) out.push(x);
  }
  return out;
}

export type Tone = "neutral" | "accent" | "success" | "danger" | "info";
export function revTone(s: RevStatus | null): Tone {
  return s === "released" ? "success" : s === "draft" ? "info" : "neutral";
}
export function statusLabel(s: RevStatus | null): string {
  return s ? s[0].toUpperCase() + s.slice(1) : "No revision";
}

export function canRelease(r: Revision, approver: string): boolean {
  return r.status === "draft" && approver.trim().length > 0;
}

export function splitHistory(revs: Revision[]) {
  return {
    released: revs.find((r) => r.status === "released") ?? null,
    draft: revs.find((r) => r.status === "draft") ?? null,
    older: revs.filter((r) => r.status === "superseded"),
  };
}

export function apTone(ap: Ap | null): { tone: Tone; label: string } {
  if (ap === "H") return { tone: "danger", label: "High" };
  if (ap === "M") return { tone: "accent", label: "Medium" };
  if (ap === "L") return { tone: "success", label: "Low" };
  return { tone: "neutral", label: "Not rated" };
}

export function blankRow(): FmeaRow {
  return { item: "", function: "", failure_mode: "", effect: "", severity: null, cause: "", prevention_control: "",
    occurrence: null, detection_control: "", detection: null, actions: "", owner: "", due: "", justification: "" };
}

export function effectBars(p: ParetoBar[]) {
  const max = Math.max(...p.map((x) => x.abs_effect), 0) || 1;
  return p.map((x) => ({ ...x, width: Math.round((100 * x.abs_effect) / max) }));
}

/** "12.5, 13; 14" -> [12.5, 13, 14]; blank -> []; anything not a number -> null. */
export function parseNumbers(v: string): number[] | null {
  const parts = v.split(/[,;\s]+/).filter(Boolean);
  const out = parts.map(Number);
  return out.some((n) => !Number.isFinite(n)) ? null : out;
}

export function sortedRuns(d: Pick<DoeStudy, "design">): Run[] {
  return [...d.design.runs].sort((a, b) => a.run_order - b.run_order);
}

export function resultsComplete(d: Pick<DoeStudy, "design" | "responses" | "results">) {
  const out: Record<string, { filled: number; total: number }> = {};
  for (const r of d.responses) {
    const by = d.results[r.name] ?? {};
    const filled = d.design.runs.filter((run) => (by[String(run.std_order)] ?? []).some((v) => v != null)).length;
    out[r.name] = { filled, total: d.design.runs.length };
  }
  return out;
}

export function fmtNum(v: number | null | undefined, digits = 4): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return Number(v.toPrecision(digits)).toString();
}

export function fmtP(p: number | null | undefined): string {
  if (p == null) return "—";
  return p < 0.0001 ? "< 0.0001" : p.toFixed(4);
}

export function fmtDate(iso: string | null | undefined): string {
  return iso ? iso.slice(0, 10) : "—";
}
