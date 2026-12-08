/**
 * Builds the search index from the existing list APIs (mock mode included). Loaded once when the palette
 * first opens and cached for a minute. Everything is capped so a large tenant cannot make the palette slow,
 * and each source is best effort: one failing list only removes its results.
 */
import { listLines, listMachineDevices, listMachines, listPlants } from "@/features/plants/api";
import { listIncidents } from "@/features/incidents/api";
import { listFaultCodes } from "@/features/troubleshoot/api";
import type { Line, Machine, Plant } from "@/lib/types";
import type { SearchItem } from "./rank";

const CAP = { plants: 50, lines: 200, machines: 400, deepMachines: 40, incidents: 200 } as const;
const TTL_MS = 60_000;
const enc = encodeURIComponent;

export interface Hierarchy { plants: Plant[]; lines: (Line & { plantName: string })[]; machines: (Machine & { lineName: string })[] }

let cache: { at: number; items: Promise<SearchItem[]> } | null = null;

const settle = async <T,>(p: Promise<T>, fallback: T): Promise<T> => { try { return await p; } catch { return fallback; } };

export async function loadHierarchy(): Promise<Hierarchy> {
  const plants = (await listPlants()).slice(0, CAP.plants);
  const lines = (await Promise.all(plants.map(async (p) =>
    (await settle(listLines(p.id), [] as Line[])).map((l) => ({ ...l, plantName: p.name }))))).flat().slice(0, CAP.lines);
  const machines = (await Promise.all(lines.map(async (l) =>
    (await settle(listMachines(l.id), [] as Machine[])).map((m) => ({ ...m, lineName: l.name }))))).flat().slice(0, CAP.machines);
  return { plants, lines, machines };
}

async function build(): Promise<SearchItem[]> {
  const h = await settle(loadHierarchy(), { plants: [], lines: [], machines: [] } as Hierarchy);
  const items: SearchItem[] = [
    ...h.plants.map((p): SearchItem => ({ kind: "plant", label: p.name, href: `/plants/${enc(p.id)}` })),
    ...h.lines.map((l): SearchItem => ({ kind: "line", label: l.name, sublabel: l.plantName, href: `/lines/${enc(l.id)}` })),
    ...h.machines.map((m): SearchItem => ({ kind: "machine", label: m.name, sublabel: m.lineName, href: `/machines/${enc(m.id)}`,
      keywords: [m.model, m.category].filter((x): x is string => !!x) })),
  ];
  const deep = h.machines.slice(0, CAP.deepMachines);
  const [devices, faults, incidents] = await Promise.all([
    Promise.all(deep.map(async (m) => ({ m, list: await settle(listMachineDevices(m.id), []) }))),
    Promise.all(deep.map(async (m) => ({ m, list: await settle(listFaultCodes(m.id), []) }))),
    settle(listIncidents(), { items: [], next_cursor: null }),
  ]);
  for (const { m, list } of devices) {
    const seen = new Set<string>();
    for (const d of list) {
      const cat = d.device.catalog_number;
      if (!cat || seen.has(cat)) continue;
      seen.add(cat);
      items.push({ kind: "catalog", label: cat, sublabel: `${m.name} · ${m.lineName}`, href: `/devices/${enc(d.id)}` });
    }
  }
  for (const { m, list } of faults) {
    for (const f of list) {
      items.push({ kind: "fault", label: f.code, sublabel: `${m.name}${f.meaning ? ` · ${f.meaning}` : ""}`,
        href: `/machines/${enc(m.id)}/troubleshoot?code=${enc(f.code)}`, keywords: f.meaning ? [f.meaning] : [] });
    }
  }
  for (const i of incidents.items.slice(0, CAP.incidents)) {
    items.push({ kind: "incident", label: i.title, href: `/incidents/${enc(i.id)}`,
      sublabel: [i.machine_name, i.status].filter(Boolean).join(" · "), keywords: i.fault_code ? [i.fault_code] : [] });
  }
  return items;
}

export function loadSearchIndex(force = false): Promise<SearchItem[]> {
  if (!force && cache && Date.now() - cache.at < TTL_MS) return cache.items;
  const items = build();
  cache = { at: Date.now(), items };
  items.catch(() => { cache = null; });
  return items;
}
