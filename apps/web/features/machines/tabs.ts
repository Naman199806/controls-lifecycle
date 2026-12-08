/**
 * Machine hub map (brief 103): Overview · Troubleshoot · Data · Parts · Docs, each with sub-pages.
 * Same order and labels on every machine page. Pure: unit-tested.
 */
import { cadHref } from "../parts/links";
import type { ActiveSection, Section } from "../lines/tabs";

export type MachineSectionKey = "overview" | "troubleshoot" | "data" | "parts" | "docs";
export type MachineSubKey =
  | "ask" | "incidents" | "logic"
  | "process" | "live" | "changes"
  | "spares" | "retrofit" | "fixtures"
  | "manuals" | "sops" | "hmi";

export const MACHINE_SECTION_KEYS: MachineSectionKey[] = ["overview", "troubleshoot", "data", "parts", "docs"];

const enc = encodeURIComponent;

export function machineSections(machineId: string, lineId?: string | null): Section<MachineSectionKey, MachineSubKey>[] {
  const m = `/machines/${enc(machineId)}`;
  const line = lineId ? `/lines/${enc(lineId)}` : null;
  const map: { key: MachineSectionKey; label: string; description: string; subs: [MachineSubKey, string, string][] }[] = [
    { key: "overview", label: "Overview", description: "Facts, risk, devices and open actions", subs: [] },
    { key: "troubleshoot", label: "Troubleshoot", description: "Fault codes, incidents and PLC logic", subs: [
      ["ask", "Ask / fault code", `${m}/troubleshoot`], ["incidents", "Incidents", `${m}/incidents`], ["logic", "PLC logic", `${m}/fault-trace`],
    ] },
    { key: "data", label: "Data", description: "Process parameters, live state and PLC changes", subs: [
      ["process", "Process", `${m}/process`],
      // Live is per line: open the line view focused on this machine. Without a line there is no live view.
      ["live", "Live", line ? `${line}/live?machine=${enc(machineId)}` : `${m}/process`],
      ["changes", "PLC changes", `${m}/changes`],
    ] },
    { key: "parts", label: "Parts", description: "Spares, retrofit options and fixtures", subs: [
      ["spares", "Parts and spares", `${m}/parts`], ["retrofit", "Retrofit", `${m}/retrofit`], ["fixtures", "Fixtures", cadHref(machineId)],
    ] },
    { key: "docs", label: "Docs", description: "Manuals, SOPs and the HMI view", subs: [
      ["manuals", "Manuals", `${m}/manuals`],
      // SOPs are written per line.
      ["sops", "SOPs", line ? `${line}/sops` : `${m}/manuals`],
      ["hmi", "HMI view setup", `/hmi/setup/${enc(machineId)}`],
    ] },
  ];
  return map.map((s) => {
    const subs = s.subs.map(([key, label, href]) => ({ key, label, href }));
    return { key: s.key, label: s.label, description: s.description, href: subs[0]?.href ?? m, subs };
  });
}

const SEG_TO: Record<string, [MachineSectionKey, MachineSubKey]> = {
  troubleshoot: ["troubleshoot", "ask"], incidents: ["troubleshoot", "incidents"], "fault-trace": ["troubleshoot", "logic"],
  process: ["data", "process"], live: ["data", "live"], changes: ["data", "changes"],
  parts: ["parts", "spares"], retrofit: ["parts", "retrofit"],
  manuals: ["docs", "manuals"],
};

/** Which section a path belongs to on this machine's hub (query string read for `/cad?machine=`). */
export function activeMachineSection(pathname: string, machineId: string): ActiveSection<MachineSectionKey, MachineSubKey> | null {
  const [rawPath, query = ""] = pathname.split("?");
  const p = rawPath.split("#")[0].replace(/\/+$/, "");
  const ids = new Set([enc(machineId), machineId]);
  if (p === "/cad" && ids.has(new URLSearchParams(query).get("machine") ?? "")) return { section: "parts", sub: "fixtures" };
  for (const id of ids) {
    if (p === `/hmi/setup/${id}` || p === `/hmi/${id}`) return { section: "docs", sub: "hmi" };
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
