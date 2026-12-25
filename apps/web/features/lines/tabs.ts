/**
 * Line hub map (brief 143, after briefs 103 and 104; brief 178): Plant › Line › Machine › Component. A line has six tabs,
 * Overview · Equipment · Work · Improve · Handover · Line main, and one grouped "More" menu with every other line page, one click away.
 * Nothing was removed: every old URL still opens, and maps to the tab or More group it now lives under.
 * A line page shows the line and roll-ups of its machines (with links down), never a machine-specific tool.
 * Every `/lines/[id]/...` route belongs to exactly one tab or More item; the active one comes from the URL.
 * Pure: unit-tested in features/machines/tabs.test.ts together with the machine map.
 */
import type { HomeRole } from "../../components/shell/nav-items";

/** Who is looking (brief 183). Owners and admins (admin === true) see every tab; no role (loading) sees every tab. */
export interface RoleView { role?: HomeRole | null; admin?: boolean | null }

export type LineSectionKey = "overview" | "equipment" | "work" | "improve" | "handover" | "hub" | "more";
export type LineSubKey =
  | "equipment" | "map" | "map3d"
  | "work" | "pm"
  | "kpis" | "review" | "kpicheck" | "projects" | "changeovers" | "changes" | "improvements" | "story"
  | "live" | "rounds" | "shift" | "handovers" | "meeting"
  | "hub" | "ask" | "library" | "fmea" | "doe" | "designs" | "sops" | "skills"
  | "safety" | "members"
  | "roadmap" | "sourcing" | "oem"
  | "book" | "setup" | "layout" | "draft" | "data" | "datahealth" | "simulate" | "readiness" | "accuracy" | "adoption";

export interface SubPage<K extends string = string> { key: K; label: string; href: string }
export interface Section<S extends string = string, K extends string = string> {
  key: S; label: string; href: string; description: string; subs: SubPage<K>[];
}
export interface MoreGroup<K extends string = string> { label: string; items: SubPage<K>[] }

/** The six tabs, in order (brief 178). "more" is the More menu, not a tab. */
export const LINE_SECTION_KEYS: LineSectionKey[] = ["overview", "equipment", "work", "improve", "handover", "hub"];

/** [key, label, url segment]. The segment is the existing route: URLs never change. */
type Row = [LineSubKey, string, string];
const LINE_MAP: { key: Exclude<LineSectionKey, "more">; label: string; description: string; seg: string | null; subs: Row[] }[] = [
  { key: "overview", label: "Overview", description: "The answer: status now, this week against the baseline, open stops and the biggest loss", seg: null, subs: [] },
  { key: "equipment", label: "Equipment", description: "Every machine on the line with its status; pick one to see it beside the list", seg: "equipment", subs: [
    ["equipment", "Equipment", "equipment"], ["map", "Line map", "map"], ["map3d", "3D view", "3d"],
  ] },
  { key: "work", label: "Work", description: "One list of stops, work orders and PMs due on this line", seg: "work", subs: [
    ["work", "All work", "work"], ["pm", "PM plan", "pm"],
  ] },
  { key: "improve", label: "Improve", description: "Where the line loses time, the projects and the changes that fix it", seg: "kpis", subs: [
    ["kpis", "KPIs and losses", "kpis"], ["review", "Weekly review", "review"], ["kpicheck", "KPI check", "kpi-check"], ["projects", "Projects", "projects"], ["changeovers", "Changeovers", "changeovers"], ["changes", "Changes", "changes"],
    ["improvements", "Ideas to improve", "proposals"], ["story", "Line story", "story"], ["adoption", "Adoption", "adoption"],
  ] },
  { key: "handover", label: "Handover", description: "The last shift's stops, fixes and open items, and the daily meeting", seg: "shift", subs: [] },
  { key: "hub", label: "Line main", description: "What the line knows: its items, reviews and stewards", seg: "hub", subs: [] },
];

/** The More menu, grouped. Labels in plain words. */
const MORE_MAP: { label: string; items: Row[] }[] = [
  { label: "Run the shift", items: [["live", "Live", "live"], ["rounds", "Operator rounds", "rounds"], ["handovers", "Shift handovers", "handover"]] },
  { label: "What the line knows", items: [
    ["ask", "Ask the line", "ask"], ["sops", "SOPs", "sops"], ["skills", "Skills", "skills"],
    ["library", "Library", "engineering"], ["fmea", "FMEAs", "engineering/fmea"], ["doe", "DOE", "engineering/doe"], ["designs", "Designs and fixtures", "engineering/designs"],
  ] },
  { label: "Safety and people", items: [["book", "Line book", "book"], ["safety", "Safety and quality", "loto"], ["members", "Members", "members"]] },
  { label: "Plan and buy", items: [["roadmap", "Roadmap", "roadmap"], ["sourcing", "Sourcing", "sourcing"], ["oem", "From the OEM", "oem"]] },
  { label: "Check the setup", items: [["setup", "Line setup", "setup"], ["layout", "Layout editor", "layout-editor"], ["draft", "Draft map", "draft-layout"], ["data", "Connect data", "data"], ["datahealth", "Data health", "data-health"], ["simulate", "Simulate", "simulate"], ["readiness", "Readiness", "readiness"], ["accuracy", "Answer accuracy", "accuracy"]] },
];

const enc = encodeURIComponent;

/**
 * Brief 183: the line tabs and More groups each role sees. Hidden is not blocked: every page still opens by its URL.
 * The manager has no Work tab (Fix is not theirs) and no shift or setup checks; maintenance has no Improve tab, no
 * Plan and buy and no setup checks; the line owner sees everything but the setup checks. Admins see all.
 */
const LINE_VIEW: Record<HomeRole, { tabs: LineSectionKey[]; groups: string[] }> = {
  manager: { tabs: ["overview", "equipment", "improve", "handover", "hub"], groups: ["What the line knows", "Safety and people", "Plan and buy"] },
  maintenance: { tabs: ["overview", "equipment", "work", "handover", "hub"], groups: ["Run the shift", "What the line knows", "Safety and people"] },
  "line-owner": { tabs: LINE_SECTION_KEYS, groups: ["Run the shift", "What the line knows", "Safety and people", "Plan and buy"] },
  quality: { tabs: ["overview", "equipment", "work", "improve", "handover"], groups: ["What the line knows", "Safety and people"] },
  controls: { tabs: ["overview", "equipment", "work", "handover", "hub"], groups: ["Run the shift", "What the line knows"] },
};

const seesTab = (v: RoleView | undefined, key: LineSectionKey) => !v?.role || v.admin === true || LINE_VIEW[v.role].tabs.includes(key);
const seesGroup = (v: RoleView | undefined, label: string) => !v?.role || v.admin === true || LINE_VIEW[v.role].groups.includes(label);

/** True when this view's tabs do not hold the page a path belongs to (it still opens, with a banner). */
export function lineTabHidden(pathname: string, lineId: string, v: RoleView | undefined): boolean {
  const a = activeLineSection(pathname, lineId);
  if (!a) return false;
  if (a.section !== "more") return !seesTab(v, a.section);
  const group = MORE_MAP.find((g) => g.items.some(([key]) => key === a.sub));
  return !!group && !seesGroup(v, group.label);
}

export function lineSections(lineId: string, view?: RoleView): Section<LineSectionKey, LineSubKey>[] {
  const base = `/lines/${enc(lineId)}`;
  return LINE_MAP.filter((s) => seesTab(view, s.key)).map((s) => ({
    key: s.key, label: s.label, description: s.description,
    href: s.seg ? `${base}/${s.seg}` : base,
    subs: s.subs.map(([key, label, seg]) => ({ key, label, href: `${base}/${seg}` })),
  }));
}

/** The line's More menu: every page that is not one of the four tabs, grouped. */
export function lineMore(lineId: string, view?: RoleView): MoreGroup<LineSubKey>[] {
  const base = `/lines/${enc(lineId)}`;
  return MORE_MAP.filter((g) => seesGroup(view, g.label)).map((g) => ({ label: g.label, items: g.items.map(([key, label, seg]) => ({ key, label, href: `${base}/${seg}` })) }));
}

const SEG_TO: Record<string, { section: LineSectionKey; sub: LineSubKey | null }> = Object.fromEntries([
  // The old daily-meeting URL redirects to Handover (brief 180), so it lights the Handover tab.
  ["meeting", { section: "handover" as const, sub: null }],
  ...LINE_MAP.filter((s) => s.seg && !s.subs.length).map((s) => [s.seg!, { section: s.key, sub: null }]),
  ...LINE_MAP.flatMap((s) => s.subs.map(([key, , seg]) => [seg, { section: s.key, sub: key }])),
  ...MORE_MAP.flatMap((g) => g.items.map(([key, , seg]) => [seg, { section: "more" as const, sub: key }])),
]);

export interface ActiveSection<S, K> { section: S; sub: K | null }

const clean = (p: string) => p.split(/[?#]/)[0].replace(/\/+$/, "");

/** The tab (and pill, or More item) a path belongs to on this line, or null when the path is not on this line. */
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

/** Every page as "Tab › Page" (or "More › Group") for search, with its URL for one line. */
export function lineDestinations(lineId: string, view?: RoleView): { label: string; section: string; href: string }[] {
  return [
    ...lineSections(lineId, view).flatMap((s) =>
      s.subs.length ? s.subs.map((p) => ({ label: p.label, section: s.label, href: p.href })) : [{ label: s.label, section: s.label, href: s.href }]),
    ...lineMore(lineId, view).flatMap((g) => g.items.map((p) => ({ label: p.label, section: `More › ${g.label}`, href: p.href }))),
    // Old names people still search for: both open the Handover tab (brief 180).
    ...(seesTab(view, "handover") ? [
      { label: "Shift report", section: "Handover", href: `/lines/${enc(lineId)}/shift` },
      { label: "Daily meeting", section: "Handover", href: `/lines/${enc(lineId)}/shift?view=day` },
    ] : []),
  ];
}

// ---- plant hub (brief 104) -----------------------------------------------------------------

export type PlantSectionKey = "overview" | "map" | "kpis" | "roadmap" | "sharing" | "add-data";

/** Plant: Overview (line scorecards) · Map (brief 316) · KPIs (brief 219) · Roadmap roll-up · Sharing with OEMs · Add data for the plant. */
export function plantSections(plantId: string): Section<PlantSectionKey, never>[] {
  const p = `/plants/${enc(plantId)}`;
  return [
    { key: "overview", label: "Overview", description: "Every line of the plant at a glance", href: p, subs: [] },
    { key: "map", label: "Map", description: "Every line on the plant's floor plan, by state and OEE", href: `${p}/map`, subs: [] },
    { key: "kpis", label: "KPIs", description: "OEE, losses and where to help, line by line", href: `${p}/overview`, subs: [] },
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
    if (seg === "overview") return { section: "kpis", sub: null };
    if (seg === "map" || seg === "roadmap" || seg === "sharing") return { section: seg, sub: null };
  }
  return null;
}
