/**
 * My work (brief 104), the maintenance technician's home: pure helpers, unit-tested. Which incidents come first,
 * what a scanned QR code or typed tag means, and where a fault code or a part number opens.
 */
import type { Incident } from "../incidents/types";

const enc = encodeURIComponent;

/** Assigned to me first, then open before monitoring, then most severe, then oldest. */
export function sortIncidents(items: Incident[], me: string | null): Incident[] {
  return [...items].sort((a, b) =>
    Number(b.owner_id != null && b.owner_id === me) - Number(a.owner_id != null && a.owner_id === me)
    || Number(a.status !== "open") - Number(b.status !== "open")
    || b.severity - a.severity
    || a.started_at.localeCompare(b.started_at));
}

/** Incidents on my lines: by line id, or by a machine that sits on one of my lines. */
export function onMyLines(items: Incident[], lineIds: Set<string>, machineIds: Set<string>): Incident[] {
  return items.filter((i) => (i.line_id != null && lineIds.has(i.line_id)) || (i.machine_id != null && machineIds.has(i.machine_id)));
}

/**
 * A scanned QR code or a typed tag -> a machine id. Accepts a machine link (`…/machines/{id}…`, also the HMI view
 * links `/hmi/{id}`), a machine id, or a machine name (case and spacing ignored). Null when nothing matches.
 */
export function machineFromScan(text: string, machines: { id: string; name: string }[]): string | null {
  const t = text.trim();
  if (!t) return null;
  const link = /\/(?:machines|hmi(?:\/setup)?)\/([^/?#\s]+)/.exec(t);
  if (link) { try { return decodeURIComponent(link[1]); } catch { return link[1]; } }
  const norm = (s: string) => s.toLowerCase().replace(/[\s_-]+/g, "");
  return machines.find((m) => m.id === t)?.id ?? machines.find((m) => norm(m.name) === norm(t))?.id ?? null;
}

export function faultCodeHref(machineId: string, code: string): string {
  return `/machines/${enc(machineId)}/troubleshoot?code=${enc(code.trim().slice(0, 40))}`;
}

/** Parts lookup: Spares searches the storeroom stock for the text (catalog number or description). */
export function partLookupHref(text: string): string {
  return `/spares?catalog=${enc(text.trim().slice(0, 100))}`;
}
