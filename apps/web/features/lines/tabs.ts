/**
 * Line hub map (brief 103): five sections, each with its sub-pages. Every `/lines/[id]/...` route belongs to
 * exactly one section; the active section and pill come from the URL. Pure: unit-tested in
 * features/machines/tabs.test.ts together with the machine map.
 */
export type LineSectionKey = "overview" | "run" | "improve" | "maintain" | "plan";
export type LineSubKey =
  | "live" | "shift" | "meeting"
  | "kpis" | "improvements" | "simulate" | "ask"
  | "maintenance" | "sops" | "skills" | "safety"
  | "roadmap" | "sourcing" | "oem";

export interface SubPage<K extends string = string> { key: K; label: string; href: string }
export interface Section<S extends string = string, K extends string = string> {
  key: S; label: string; href: string; description: string; subs: SubPage<K>[];
}

export const LINE_SECTION_KEYS: LineSectionKey[] = ["overview", "run", "improve", "maintain", "plan"];

/** [key, label, url segment]. The segment is the existing route: URLs never change. */
const LINE_MAP: { key: LineSectionKey; label: string; description: string; subs: [LineSubKey, string, string][] }[] = [
  { key: "overview", label: "Overview", description: "Machines, OEE today, top loss, open incidents and shift status", subs: [] },
  { key: "run", label: "Run", description: "What is happening on the line now and this shift", subs: [
    ["live", "Live", "live"], ["shift", "Shift report", "shift"], ["meeting", "Daily meeting", "meeting"],
  ] },
  { key: "improve", label: "Improve", description: "Where the line loses time and what to change", subs: [
    ["kpis", "Losses & KPIs", "kpis"], ["improvements", "Improvements", "proposals"], ["simulate", "Simulate", "simulate"], ["ask", "Ask the line", "ask"],
  ] },
  { key: "maintain", label: "Maintain", description: "Keeping the line running safely", subs: [
    ["maintenance", "Maintenance plan", "pm"], ["sops", "SOPs", "sops"], ["skills", "Skills", "skills"], ["safety", "Safety & quality", "loto"],
  ] },
  { key: "plan", label: "Plan", description: "Obsolescence, buying and what the OEMs publish", subs: [
    ["roadmap", "Roadmap", "roadmap"], ["sourcing", "Sourcing", "sourcing"], ["oem", "From the OEM", "oem"],
  ] },
];

const enc = encodeURIComponent;

export function lineSections(lineId: string): Section<LineSectionKey, LineSubKey>[] {
  const base = `/lines/${enc(lineId)}`;
  return LINE_MAP.map((s) => {
    const subs = s.subs.map(([key, label, seg]) => ({ key, label, href: `${base}/${seg}` }));
    return { key: s.key, label: s.label, description: s.description, href: subs[0]?.href ?? base, subs };
  });
}

const SEG_TO: Record<string, { section: LineSectionKey; sub: LineSubKey }> = Object.fromEntries(
  LINE_MAP.flatMap((s) => s.subs.map(([key, , seg]) => [seg, { section: s.key, sub: key }])),
);

export interface ActiveSection<S, K> { section: S; sub: K | null }

const clean = (p: string) => p.split(/[?#]/)[0].replace(/\/+$/, "");

/** The section (and pill) a path belongs to on this line's hub, or null when the path is not on this line. */
export function activeLineSection(pathname: string, lineId: string): ActiveSection<LineSectionKey, LineSubKey> | null {
  const p = clean(pathname);
  for (const base of new Set([`/lines/${enc(lineId)}`, `/lines/${lineId}`])) {
    if (p === base) return { section: "overview", sub: null };
    if (p.startsWith(base + "/")) return SEG_TO[p.slice(base.length + 1).split("/")[0]] ?? null;
  }
  return null;
}

/** Every sub-page as "Section › Page" for search, with its URL for one line. */
export function lineDestinations(lineId: string): { label: string; section: string; href: string }[] {
  return lineSections(lineId).flatMap((s) =>
    s.subs.length ? s.subs.map((p) => ({ label: p.label, section: s.label, href: p.href })) : [{ label: s.label, section: s.label, href: s.href }]);
}
