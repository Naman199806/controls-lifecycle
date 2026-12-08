/** Machine hub tabs (brief 90): one list, same order and labels on every machine sub-page. Pure: unit-tested. */
import { cadHref } from "../parts/links";

export type MachineTabKey = "overview" | "troubleshoot" | "logic" | "changes" | "incidents" | "process" | "live" | "retrofit" | "parts" | "manuals";

export interface MachineTab { key: MachineTabKey; label: string; href: string }

const enc = encodeURIComponent;

export function machineTabs(machineId: string, lineId?: string | null): MachineTab[] {
  const m = `/machines/${enc(machineId)}`;
  return [
    { key: "overview", label: "Overview", href: m },
    { key: "troubleshoot", label: "Troubleshoot", href: `${m}/troubleshoot` },
    { key: "logic", label: "PLC logic", href: `${m}/fault-trace` },
    { key: "changes", label: "PLC changes", href: `${m}/changes` },
    // Brief 88 builds the incidents page; the tab is a link only until then.
    { key: "incidents", label: "Incidents", href: `${m}/incidents` },
    { key: "process", label: "Process", href: `${m}/process` },
    // Live is per line: open the line view focused on this machine.
    { key: "live", label: "Live", href: lineId ? `/lines/${enc(lineId)}/live?machine=${enc(machineId)}` : `${m}/live` },
    { key: "retrofit", label: "Retrofit", href: `${m}/retrofit` },
    { key: "parts", label: "Parts (CAD)", href: cadHref(machineId) },
    { key: "manuals", label: "Manuals", href: `${m}/manuals` },
  ];
}

/** Which tab a path belongs to (the Overview tab only on the machine page itself). */
export function activeMachineTab(pathname: string, machineId: string): MachineTabKey | null {
  const m = `/machines/${enc(machineId)}`;
  const p = pathname.replace(/\/+$/, "");
  if (p === m || p === `/machines/${machineId}`) return "overview";
  const rest = p.startsWith(m + "/") ? p.slice(m.length + 1) : p.startsWith(`/machines/${machineId}/`) ? p.slice(`/machines/${machineId}/`.length) : null;
  if (rest == null) return p === "/cad" ? "parts" : null;
  const seg = rest.split("/")[0];
  if (seg === "fault-trace") return "logic";
  if (seg === "changes") return "changes";
  const keys: MachineTabKey[] = ["troubleshoot", "incidents", "process", "live", "retrofit", "manuals"];
  return keys.includes(seg as MachineTabKey) ? (seg as MachineTabKey) : null;
}

/** Badge text: a count above zero, nothing otherwise (a zero badge is noise). */
export function badgeText(n: number | null | undefined): string | null {
  if (n == null || n <= 0) return null;
  return n > 99 ? "99+" : String(n);
}
