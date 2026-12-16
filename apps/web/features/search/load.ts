/**
 * Builds the search index from the existing list APIs (mock mode included). Loaded once when the palette
 * first opens and cached for a minute. Everything is capped so a large tenant cannot make the palette slow,
 * and each source is best effort: one failing list only removes its results.
 */
import { listLines, listMachineDevices, listMachines, listPlants } from "@/features/plants/api";
import { listIncidents } from "@/features/incidents/api";
import { listAlarmMap } from "@/features/hmi/api";
import { listMachineWorkOrders } from "@/features/work-orders/api";
import type { WorkOrder } from "@/features/work-orders/types";
import type { AlarmRow } from "@/features/hmi/types";
import type { FaultCode } from "@/features/troubleshoot/types";
import { listFaultCodes } from "@/features/troubleshoot/api";
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "@/lib/api/schema";
import type { Line, Machine, Plant, StoredDevice } from "@/lib/types";
import type { SearchItem } from "./rank";

const CAP = { plants: 50, lines: 200, machines: 400, deepMachines: 40, incidents: 200 } as const;
const TTL_MS = 60_000;
const enc = encodeURIComponent;
type SearchIndex = components["schemas"]["SearchIndexOut"];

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

type Listed<T> = { m: Hierarchy["machines"][number]; list: T[] };
interface Gathered {
  h: Hierarchy;
  devices: Listed<Pick<StoredDevice, "id" | "device">>[];
  faults: Listed<Pick<FaultCode, "code" | "meaning">>[];
  alarms: Listed<Pick<AlarmRow, "alarm_text" | "fault_code">>[];
  orders: Listed<Pick<WorkOrder, "description" | "external_id" | "closed_at" | "part_ref" | "failure_code">>[];
}

/** Signed in, the server gathers the palette's rows in one request (brief 220), with the same caps and order. */
async function gatherFromIndex(): Promise<Gathered> {
  const x = await api.get<SearchIndex>("/search/index");
  const plantName = new Map(x.plants.map((p) => [p.id, p.name]));
  const lines = x.lines.map((l) => ({ ...l, plantName: plantName.get(l.plant_id) ?? "" }));
  const lineName = new Map(lines.map((l) => [l.id, l.name]));
  const machines = x.machines.map((m) => ({ ...m, lineName: lineName.get(m.line_id) ?? "" })) as Hierarchy["machines"];
  const deep = machines.slice(0, CAP.deepMachines);
  const by = <T,>(rows: T[], key: (r: T) => string | null | undefined) => {
    const out = new Map<string, T[]>();
    for (const r of rows) { const k = key(r) ?? ""; const list = out.get(k); if (list) list.push(r); else out.set(k, [r]); }
    return out;
  };
  const devices = by(x.devices, (d) => d.machine_id);
  const orders = by(x.work_orders, (w) => w.machine_id);
  const faults = new Map(x.faults.map((f) => [f.machine_id, f.items]));
  const alarms = new Map(x.alarms.map((a) => [a.machine_id, a.items]));
  return {
    h: { plants: x.plants as Plant[], lines: lines as Hierarchy["lines"], machines },
    devices: deep.map((m) => ({ m, list: (devices.get(m.id) ?? []) as StoredDevice[] })),
    faults: deep.map((m) => ({ m, list: faults.get(m.id) ?? [] })),
    alarms: deep.map((m) => ({ m, list: alarms.get(m.id) ?? [] })),
    orders: deep.map((m) => ({ m, list: (orders.get(m.id) ?? []) as WorkOrder[] })),
  };
}

/** The same rows from the per-item lists: demo mode, or an API without /search/index. */
async function gatherPerMachine(): Promise<Gathered> {
  const h = await settle(loadHierarchy(), { plants: [], lines: [], machines: [] } as Hierarchy);
  const deep = h.machines.slice(0, CAP.deepMachines);
  const [devices, faults, alarms, orders] = await Promise.all([
    Promise.all(deep.map(async (m) => ({ m, list: await settle(listMachineDevices(m.id), []) }))),
    Promise.all(deep.map(async (m) => ({ m, list: await settle(listFaultCodes(m.id), []) }))),
    Promise.all(deep.map(async (m) => ({ m, list: (await settle(listAlarmMap(m.id), { items: [], next_cursor: null })).items }))),
    Promise.all(deep.map(async (m) => ({ m, list: await settle(listMachineWorkOrders(m.id), []) }))),
  ]);
  return { h, devices, faults, alarms, orders };
}

async function build(): Promise<SearchItem[]> {
  const [{ h, devices, faults, alarms, orders }, incidents] = await Promise.all([
    API_CONFIGURED ? gatherFromIndex().catch(gatherPerMachine) : gatherPerMachine(),
    settle(listIncidents(), { items: [], next_cursor: null }),
  ]);
  const items: SearchItem[] = [
    ...h.plants.map((p): SearchItem => ({ kind: "plant", label: p.name, href: `/plants/${enc(p.id)}` })),
    ...h.lines.map((l): SearchItem => ({ kind: "line", label: l.name, sublabel: l.plantName, href: `/lines/${enc(l.id)}` })),
    ...h.machines.map((m): SearchItem => ({ kind: "machine", label: m.name, sublabel: m.lineName, href: `/machines/${enc(m.id)}`,
      keywords: [m.model, m.category].filter((x): x is string => !!x) })),
  ];
  for (const m of h.machines) {
    items.push({ kind: "hmi", label: `${m.name} HMI screen`, sublabel: m.lineName, href: `/hmi/setup/${enc(m.id)}`, keywords: ["hmi", "panel", "alarm map", "screen"] });
  }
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
      items.push({ kind: "fault", label: f.code, sublabel: `${m.name} · ${m.lineName}${f.meaning ? ` · ${f.meaning}` : ""}`,
        href: `/machines/${enc(m.id)}/troubleshoot?code=${enc(f.code)}`, keywords: f.meaning ? [f.meaning] : [] });
    }
  }
  for (const { m, list } of alarms) {
    for (const a of list) {
      items.push({ kind: "alarm", label: a.alarm_text, sublabel: `${m.name} · ${m.lineName}${a.fault_code ? ` · ${a.fault_code}` : ""}`,
        href: a.fault_code ? `/machines/${enc(m.id)}/troubleshoot?code=${enc(a.fault_code)}` : `/hmi/setup/${enc(m.id)}`,
        keywords: a.fault_code ? [a.fault_code] : [] });
    }
  }
  for (const { m, list } of orders) {
    for (const w of list.filter((o) => !o.closed_at)) {
      items.push({ kind: "workorder", label: w.description || w.external_id, sublabel: `${m.name} · ${m.lineName} · ${w.external_id}`,
        href: `/machines/${enc(m.id)}/work-orders`, keywords: [w.external_id, w.part_ref ?? "", w.failure_code ?? ""].filter(Boolean) });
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
