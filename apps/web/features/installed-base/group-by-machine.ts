import type { Device, Match } from "@/lib/types";

export const UNGROUPED = "Ungrouped";

export interface Coverage { exact: number; series_mismatch: number; no_spare: number; unknown: number }
export interface MachineGroup { machine: string; controller: Device | null; devices: Device[]; coverage: Coverage }

/** Client-side stand-in until the store package ships a machine model: a machine is a
 *  controller plus everything whose parent chain reaches it. Broken chains and cycles go
 *  to "Ungrouped". Display-only; it decides nothing about compatibility. */
export function groupByMachine(devices: Device[], matches?: Match[] | null): MachineGroup[] {
  const byName = new Map(devices.map((d) => [d.name, d]));
  const matchBy = new Map((matches ?? []).map((m) => [m.device_name, m.match_type]));

  function root(d: Device): Device | null {
    const seen = new Set<string>();
    let cur: Device | undefined = d;
    while (cur && !seen.has(cur.name)) {
      if (cur.is_controller) return cur;
      seen.add(cur.name);
      cur = cur.parent && cur.parent !== cur.name ? byName.get(cur.parent) : undefined;
    }
    return null;
  }

  const groups = new Map<string, MachineGroup>();
  const ungrouped: MachineGroup = { machine: UNGROUPED, controller: null, devices: [], coverage: empty() };
  for (const d of devices) {
    const c = root(d);
    let g = ungrouped;
    if (c) {
      g = groups.get(c.name) ?? { machine: c.name, controller: c, devices: [], coverage: empty() };
      groups.set(c.name, g);
    }
    g.devices.push(d);
    g.coverage[matchBy.get(d.name) ?? "unknown"]++;
  }
  const out = [...groups.values()];
  if (ungrouped.devices.length) out.push(ungrouped);
  return out;
}

function empty(): Coverage {
  return { exact: 0, series_mismatch: 0, no_spare: 0, unknown: 0 };
}
