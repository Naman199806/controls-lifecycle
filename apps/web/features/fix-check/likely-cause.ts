/**
 * "Likely cause" for the Act form: the fix a person wrote down the last time this fault was closed on this machine.
 * It is quoted with its source, never worked out here. Pure: unit-tested.
 */
import type { Incident } from "../incidents/types";

export interface PastFix { text: string; source: string; href: string }

export function pastFix(incidents: Incident[], fault: string, machineId: string | null): PastFix | null {
  const f = fault.trim().toLowerCase();
  const hit = incidents
    .filter((i) => i.fix_text?.trim() && (machineId == null || i.machine_id === machineId)
      && [i.fault_code, i.title].some((x) => x?.trim().toLowerCase() === f))
    .sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at))[0];
  if (!hit) return null;
  const day = hit.started_at.slice(0, 10);
  return { text: hit.fix_text!.trim(), source: `Fix written on the stop "${hit.title}", ${day}`, href: hit.href };
}
