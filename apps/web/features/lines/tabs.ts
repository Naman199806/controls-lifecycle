/**
 * Line hub map (briefs 103, 104): five sections, each with its sub-pages. Brief 104 made the hierarchy strict:
 * a line page shows the line and roll-ups of its machines (with links down), never a machine-specific tool. PM
 * plans, machine KPIs, incidents and LOTO records of one machine live under that machine.
 * Every `/lines/[id]/...` route belongs to exactly one section; the active section and pill come from the URL.
 * Pure: unit-tested in features/machines/tabs.test.ts together with the machine map.
 */
export type LineSectionKey = "overview" | "run" | "improve" | "plan" | "engineering";
export type LineSubKey =
  | "live" | "shift" | "meeting" | "pm"
  | "kpis" | "story" | "improvements" | "simulate" | "ask"
  | "roadmap" | "sourcing" | "oem"
  | "accuracy" | "readiness" | "projects" | "adoption" | "hub" | "members" | "changes" | "library" | "fmea" | "doe" | "designs" | "sops" | "skills" | "safety";

export interface SubPage<K extends string = string> { key: K; label: string; href: string }
export interface Section<S extends string = string, K extends string = string> {
  key: S; label: string; href: string; description: string; subs: SubPage<K>[];
}

export const LINE_SECTION_KEYS: LineSectionKey[] = ["overview", "run", "improve", "plan", "engineering"];

/** [key, label, url segment]. The segment is the existing route: URLs never change. Brief 104 addendum (Dec 8). */
const LINE_MAP: { key: LineSectionKey; label: string; description: string; subs: [LineSubKey, string, string][] }[] = [
  { key: "overview", label: "Overview", description: "Machines, OEE today, top loss, open incidents and shift status", subs: [] },
  { key: "run", label: "Run", description: "What is happening on the line now and this shift, and the PMs due", subs: [
    ["live", "Live", "live"], ["shift", "Shift report", "shift"], ["meeting", "Daily meeting", "meeting"], ["pm", "PMs due", "pm"],
  ] },
  { key: "improve", label: "Improve", description: "Where the line loses time, the story behind it and what to change", subs: [
    ["kpis", "KPIs & losses", "kpis"], ["story", "Line story", "story"], ["improvements", "Improvements", "proposals"],
    ["simulate", "Simulate", "simulate"], ["ask", "Ask the line", "ask"], ["accuracy", "Answer accuracy", "accuracy"], ["readiness", "Readiness", "readiness"], ["projects", "Projects", "projects"], ["adoption", "Adoption", "adoption"],
  ] },
  { key: "plan", label: "Plan", description: "Obsolescence, buying and what the OEMs publish", subs: [
    ["roadmap", "Roadmap", "roadmap"], ["sourcing", "Sourcing", "sourcing"], ["oem", "From the OEM", "oem"],
  ] },
  { key: "engineering", label: "Engineering", description: "The line's library (FMEAs, DOE, designs and fixtures), SOPs, skills and safety", subs: [
    ["hub", "Line main", "hub"], ["members", "Members", "members"], ["library", "Library", "engineering"], ["fmea", "FMEAs", "engineering/fmea"], ["doe", "DOE", "engineering/doe"],
    ["designs", "Designs & fixtures", "engineering/designs"], ["sops", "SOPs", "sops"], ["skills", "Skills", "skills"], ["safety", "Safety & quality", "loto"], ["changes", "Changes", "changes"],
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
    if (p.startsWith(base + "/")) {
      const parts = p.slice(base.length + 1).split("/");
      return SEG_TO[parts.slice(0, 2).join("/")] ?? SEG_TO[parts[0]] ?? null;
    }
  }
  return null;
}

/** Every sub-page as "Section › Page" for search, with its URL for one line. */
export function lineDestinations(lineId: string): { label: string; section: string; href: string }[] {
  return lineSections(lineId).flatMap((s) =>
    s.subs.length ? s.subs.map((p) => ({ label: p.label, section: s.label, href: p.href })) : [{ label: s.label, section: s.label, href: s.href }]);
}

// ---- plant hub (brief 104) -----------------------------------------------------------------

export type PlantSectionKey = "overview" | "roadmap" | "sharing" | "add-data";

/** Plant: Overview (line scorecards) · Roadmap roll-up · Sharing with OEMs · Add data for the plant. */
export function plantSections(plantId: string): Section<PlantSectionKey, never>[] {
  const p = `/plants/${enc(plantId)}`;
  return [
    { key: "overview", label: "Overview", description: "Every line of the plant at a glance", href: p, subs: [] },
    { key: "roadmap", label: "Roadmap", description: "Obsolescence and capex roll-up across the lines", href: `${p}/roadmap`, subs: [] },
    { key: "sharing", label: "Sharing", description: "What this plant shares with its OEMs", href: `${p}/sharing`, subs: [] },
    { key: "add-data", label: "Add data", description: "Upload and import for this plant", href: `/add-data?plant=${enc(plantId)}`, subs: [] },
  ];
}

export function activePlantSection(pathname: string, plantId: string): ActiveSection<PlantSectionKey, never> | null {
  const p = clean(pathname);
  for (const base of new Set([`/plants/${enc(plantId)}`, `/plants/${plantId}`])) {
    if (p === base) return { section: "overview", sub: null };
    const seg = p.startsWith(base + "/") ? p.slice(base.length + 1).split("/")[0] : null;
    if (seg === "roadmap" || seg === "sharing") return { section: seg, sub: null };
  }
  return null;
}
