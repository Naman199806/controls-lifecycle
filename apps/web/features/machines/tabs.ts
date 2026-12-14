/**
 * Machine hub map (brief 143, after briefs 103 and 104; Record added by brief 197): four tabs, Now · Record · Parts and documents · History, and one
 * grouped "More" menu with every other machine page (fault trace, process, retrofit, LOTO, performance, notes...).
 * Nothing was removed: every old URL still opens and maps to the tab or More item it now lives under.
 * Anything about one machine lives here. Same order and labels on every machine page. Pure: unit-tested.
 */
import { cadHref } from "../parts/links";
import type { ActiveSection, MoreGroup, Section } from "../lines/tabs";

export type MachineSectionKey = "now" | "record" | "parts" | "history" | "more";
export type MachineSubKey =
  | "spares" | "program" | "manuals"
  | "ask" | "logic" | "notes" | "book"
  | "kpis" | "live" | "process" | "downtime"
  | "pm" | "workorders" | "incidents" | "loto" | "changes"
  | "retrofit" | "fixtures" | "quotes"
  | "sops" | "hmi";

/** The four tabs, in order (brief 197 added Record). "more" is the More menu, not a tab. */
export const MACHINE_SECTION_KEYS: MachineSectionKey[] = ["now", "record", "parts", "history"];

const enc = encodeURIComponent;

/** `lineId` is accepted for symmetry with machineMore; the three tabs do not depend on the line. */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export function machineSections(machineId: string, _lineId?: string | null): Section<MachineSectionKey, MachineSubKey>[] {
  const m = `/machines/${enc(machineId)}`;
  return [
    { key: "now", label: "Now", description: "Status, stops over 30 days, open work and answers about this machine", href: m, subs: [] },
    { key: "record", label: "Record", description: "Nameplate, manuals, drawings, fault codes, PLC program backup, contacts and what is still missing", href: `${m}/record`, subs: [] },
    { key: "parts", label: "Parts and documents", description: "Its parts with spares, bin and lifecycle, the PLC program and its manuals", href: `${m}/parts`, subs: [
      { key: "spares", label: "Parts and spares", href: `${m}/parts` },
      { key: "program", label: "PLC program", href: `${m}/devices` },
      { key: "manuals", label: "Manuals", href: `${m}/manuals` },
    ] },
    { key: "history", label: "History", description: "One timeline: stops, work orders, fixes, PLC changes and part swaps", href: `${m}/history`, subs: [] },
  ];
}

/** The machine's More menu: every machine page that is not one of the three tabs, grouped. */
export function machineMore(machineId: string, lineId?: string | null): MoreGroup<MachineSubKey>[] {
  const m = `/machines/${enc(machineId)}`;
  const line = lineId ? `/lines/${enc(lineId)}` : null;
  return [
    { label: "Fix a fault", items: [
      { key: "ask", label: "Ask / fault code", href: `${m}/troubleshoot` },
      { key: "logic", label: "PLC logic", href: `${m}/fault-trace` },
      { key: "notes", label: "Notes", href: `${m}/knowledge` },
      { key: "book", label: "Line book", href: `${m}/book` },
    ] },
    { label: "Performance", items: [
      { key: "kpis", label: "OEE and downtime", href: `${m}/performance` },
      // Live is per line: open the line view focused on this machine. Without a line there is no live view.
      { key: "live", label: "Live", href: line ? `${line}/live?machine=${enc(machineId)}` : `${m}/performance` },
      { key: "process", label: "Process", href: `${m}/process` },
      { key: "downtime", label: "Downtime log", href: `${m}/downtime` },
    ] },
    { label: "Maintenance", items: [
      { key: "pm", label: "PM plan", href: `${m}/pm` },
      { key: "workorders", label: "Work orders", href: `${m}/work-orders` },
      { key: "incidents", label: "Stops", href: `${m}/incidents` },
      { key: "loto", label: "Lockout (LOTO)", href: `${m}/loto` },
      { key: "changes", label: "PLC changes", href: `${m}/changes` },
    ] },
    { label: "Upgrade and buy", items: [
      { key: "retrofit", label: "Retrofit", href: `${m}/retrofit` },
      { key: "fixtures", label: "Fixtures", href: cadHref(machineId) },
      { key: "quotes", label: "Quotes", href: `/sourcing/new?machine=${enc(machineId)}${lineId ? `&line=${enc(lineId)}` : ""}` },
    ] },
    { label: "On the floor", items: [
      // SOPs are written per line.
      { key: "sops", label: "SOPs", href: line ? `${line}/sops` : `${m}/manuals` },
      { key: "hmi", label: "HMI view", href: `/hmi/setup/${enc(machineId)}` },
    ] },
  ];
}

const SEG_TO: Record<string, [MachineSectionKey, MachineSubKey | null]> = {
  record: ["record", null], parts: ["parts", "spares"], devices: ["parts", "program"], manuals: ["parts", "manuals"],
  history: ["history", null],
  troubleshoot: ["more", "ask"], "fault-trace": ["more", "logic"], knowledge: ["more", "notes"], book: ["more", "book"],
  performance: ["more", "kpis"], live: ["more", "live"], process: ["more", "process"], downtime: ["more", "downtime"],
  pm: ["more", "pm"], "work-orders": ["more", "workorders"], incidents: ["more", "incidents"], loto: ["more", "loto"],
  changes: ["more", "changes"], retrofit: ["more", "retrofit"],
};

/** Which tab or More item a path belongs to on this machine (query string read for `/cad?machine=`, `/sourcing/new?machine=`). */
export function activeMachineSection(pathname: string, machineId: string): ActiveSection<MachineSectionKey, MachineSubKey> | null {
  const [rawPath, query = ""] = pathname.split("?");
  const p = rawPath.split("#")[0].replace(/\/+$/, "");
  const ids = new Set([enc(machineId), machineId]);
  const qMachine = new URLSearchParams(query).get("machine") ?? "";
  if (p === "/cad" && ids.has(qMachine)) return { section: "more", sub: "fixtures" };
  if (p === "/sourcing/new" && ids.has(qMachine)) return { section: "more", sub: "quotes" };
  for (const id of ids) {
    if (p === `/hmi/setup/${id}` || p === `/hmi/${id}`) return { section: "more", sub: "hmi" };
    const base = `/machines/${id}`;
    if (p === base) return { section: "now", sub: null };
    if (p.startsWith(base + "/")) {
      const hit = SEG_TO[p.slice(base.length + 1).split("/")[0]];
      return hit ? { section: hit[0], sub: hit[1] } : null;
    }
  }
  return null;
}

/** Every machine page as "Tab › Page" (or "More › Group") for search. */
export function machineDestinations(machineId: string, lineId?: string | null): { label: string; section: string; href: string }[] {
  return [
    ...machineSections(machineId, lineId).flatMap((s) =>
      s.subs.length ? s.subs.map((p) => ({ label: p.label, section: s.label, href: p.href })) : [{ label: `Machine ${s.label.toLowerCase()}`, section: s.label, href: s.href }]),
    ...machineMore(machineId, lineId).flatMap((g) => g.items.map((p) => ({ label: p.label, section: `More › ${g.label}`, href: p.href }))),
  ];
}

/** Badge text: a count above zero, nothing otherwise (a zero badge is noise). */
export function badgeText(n: number | null | undefined): string | null {
  if (n == null || n <= 0) return null;
  return n > 99 ? "99+" : String(n);
}
