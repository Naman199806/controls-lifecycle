/**
 * Machine hub map (briefs 103, 104 + addendum): Overview · Performance · Maintenance & history · Troubleshoot · Parts ·
 * Knowledge, each with
 * sub-pages. Brief 104 made the hierarchy strict: anything about one machine (its KPIs, PMs, process, incidents,
 * LOTO, parts, PLC) lives here. Same order and labels on every machine page. Pure: unit-tested.
 */
import { cadHref } from "../parts/links";
import type { ActiveSection, Section } from "../lines/tabs";

export type MachineSectionKey = "overview" | "performance" | "maintenance" | "troubleshoot" | "parts" | "knowledge";
export type MachineSubKey =
  | "kpis" | "live" | "process"
  | "history" | "pm" | "workorders" | "incidents" | "downtime" | "loto" | "changes"
  | "ask" | "logic"
  | "spares" | "retrofit" | "fixtures" | "quotes"
  | "notes" | "manuals" | "sops" | "hmi";

export const MACHINE_SECTION_KEYS: MachineSectionKey[] = ["overview", "performance", "maintenance", "troubleshoot", "parts", "knowledge"];

const enc = encodeURIComponent;

/** Brief 104 addendum (Dec 8): Overview · Performance · Maintenance & history · Troubleshoot · Parts · Knowledge. */
export function machineSections(machineId: string, lineId?: string | null): Section<MachineSectionKey, MachineSubKey>[] {
  const m = `/machines/${enc(machineId)}`;
  const line = lineId ? `/lines/${enc(lineId)}` : null;
  const map: { key: MachineSectionKey; label: string; description: string; subs: [MachineSubKey, string, string][] }[] = [
    { key: "overview", label: "Overview", description: "Facts, risk, devices and open actions", subs: [] },
    { key: "performance", label: "Performance", description: "KPIs, downtime, live state and process", subs: [
      ["kpis", "OEE & downtime", `${m}/performance`],
      // Live is per line: open the line view focused on this machine. Without a line there is no live view.
      ["live", "Live", line ? `${line}/live?machine=${enc(machineId)}` : `${m}/performance`],
      ["process", "Process", `${m}/process`],
    ] },
    { key: "maintenance", label: "Maintenance & history", description: "Everything that happened to this machine and the work on it", subs: [
      ["history", "History", `${m}/history`], ["pm", "PM plan", `${m}/pm`], ["workorders", "Work orders", `${m}/work-orders`],
      ["incidents", "Incidents", `${m}/incidents`], ["downtime", "Downtime log", `${m}/downtime`], ["loto", "LOTO", `${m}/loto`],
      ["changes", "PLC changes", `${m}/changes`],
    ] },
    { key: "troubleshoot", label: "Troubleshoot", description: "Fault codes and PLC logic", subs: [
      ["ask", "Ask / fault code", `${m}/troubleshoot`], ["logic", "PLC logic", `${m}/fault-trace`],
    ] },
    { key: "parts", label: "Parts", description: "Spares with stock, retrofit options, fixtures and quotes", subs: [
      ["spares", "Parts and spares", `${m}/parts`], ["retrofit", "Retrofit", `${m}/retrofit`], ["fixtures", "Fixtures", cadHref(machineId)],
      ["quotes", "Quotes", `/sourcing/new?machine=${enc(machineId)}${lineId ? `&line=${enc(lineId)}` : ""}`],
    ] },
    { key: "knowledge", label: "Knowledge", description: "Machine notes, manuals, SOPs, drawings and the HMI view", subs: [
      ["notes", "Notes", `${m}/knowledge`], ["manuals", "Manuals", `${m}/manuals`],
      // SOPs are written per line.
      ["sops", "SOPs", line ? `${line}/sops` : `${m}/manuals`],
      ["hmi", "HMI view", `/hmi/setup/${enc(machineId)}`],
    ] },
  ];
  return map.map((s) => {
    const subs = s.subs.map(([key, label, href]) => ({ key, label, href }));
    return { key: s.key, label: s.label, description: s.description, href: subs[0]?.href ?? m, subs };
  });
}

const SEG_TO: Record<string, [MachineSectionKey, MachineSubKey]> = {
  performance: ["performance", "kpis"], process: ["performance", "process"], live: ["performance", "live"],
  history: ["maintenance", "history"], pm: ["maintenance", "pm"], "work-orders": ["maintenance", "workorders"],
  incidents: ["maintenance", "incidents"], downtime: ["maintenance", "downtime"], loto: ["maintenance", "loto"],
  changes: ["maintenance", "changes"],
  troubleshoot: ["troubleshoot", "ask"], "fault-trace": ["troubleshoot", "logic"],
  parts: ["parts", "spares"], retrofit: ["parts", "retrofit"],
  knowledge: ["knowledge", "notes"], manuals: ["knowledge", "manuals"],
};

/** Which section a path belongs to on this machine's hub (query string read for `/cad?machine=`, `/sourcing/new?machine=`). */
export function activeMachineSection(pathname: string, machineId: string): ActiveSection<MachineSectionKey, MachineSubKey> | null {
  const [rawPath, query = ""] = pathname.split("?");
  const p = rawPath.split("#")[0].replace(/\/+$/, "");
  const ids = new Set([enc(machineId), machineId]);
  const qMachine = new URLSearchParams(query).get("machine") ?? "";
  if (p === "/cad" && ids.has(qMachine)) return { section: "parts", sub: "fixtures" };
  if (p === "/sourcing/new" && ids.has(qMachine)) return { section: "parts", sub: "quotes" };
  for (const id of ids) {
    if (p === `/hmi/setup/${id}` || p === `/hmi/${id}`) return { section: "knowledge", sub: "hmi" };
    const base = `/machines/${id}`;
    if (p === base) return { section: "overview", sub: null };
    if (p.startsWith(base + "/")) {
      const hit = SEG_TO[p.slice(base.length + 1).split("/")[0]];
      return hit ? { section: hit[0], sub: hit[1] } : null;
    }
  }
  return null;
}

/** Badge text: a count above zero, nothing otherwise (a zero badge is noise). */
export function badgeText(n: number | null | undefined): string | null {
  if (n == null || n <= 0) return null;
  return n > 99 ? "99+" : String(n);
}
