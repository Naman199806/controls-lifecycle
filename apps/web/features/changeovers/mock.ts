/** The demo without an API: sample.json is made by the server's own rules (services/api/tests/test_changeovers_routes.py),
 *  so the numbers follow the real fixed rules. What a person does in the demo is kept in this browser. */
import sample from "./sample.json";
import { removedValues } from "../raw-kept/api";
import { applyOps, withDemoOps, type Queued } from "./logic";
import type { Floor, Op, OpResult, Overview, Setting, Template } from "./types";

const KEY = "racklore.changeover.demo.v1";
interface Demo { ops: Queued[]; templates: Record<string, Template[]>; settings: Record<string, Setting>; links: Record<string, Overview["projects"]> }
const empty = (): Demo => ({ ops: [], templates: {}, settings: {}, links: {} });
function read(): Demo {
  try { return { ...empty(), ...JSON.parse(window.localStorage.getItem(KEY) ?? "{}") }; } catch { return empty(); }
}
function write(d: Demo) { try { window.localStorage.setItem(KEY, JSON.stringify(d)); } catch { /* memory only */ } }
const tick = () => new Promise((r) => setTimeout(r, 80));
const data = sample as unknown as Overview;

const templatesOf = (d: Demo, lineId: string) => d.templates[lineId] ?? data.templates;

export async function mockOverview(lineId: string): Promise<Overview> {
  await tick();
  const d = read();
  const { items } = await removedValues();               // the sample of brief 376, when a test asks for it
  const log = data.log.map((e) => ({ ...e, raw_removed: e.source === "data" && items.some((i) => e.start < i.removed_before) }));
  return { ...data, line_id: lineId, log: withDemoOps(log, d.ops, lineId), setting: d.settings[lineId] ?? data.setting, templates: templatesOf(d, lineId),
    projects: [...(d.links[lineId] ?? []), ...data.projects] };
}

export async function mockFloor(lineId: string, lineName: string): Promise<Floor> {
  await tick();
  const d = read();
  const templates = templatesOf(d, lineId);
  const floor: Floor = { line_id: lineId, line_name: lineName, templates, open_runs: [],
    products: [...new Set(templates.flatMap((t) => [t.from_product ?? "", t.to_product ?? ""]).filter(Boolean))].sort() };
  return { ...floor, open_runs: applyOps(floor, d.ops) };
}

export async function mockSync(items: Op[]): Promise<OpResult[]> {
  await tick();
  const d = read();
  const seen = new Set(d.ops.map((x) => x.client_id));
  write({ ...d, ops: [...d.ops, ...items.filter((x) => !seen.has(x.client_id))] });
  return items.map((x) => ({ client_id: x.client_id, status: seen.has(x.client_id) ? "duplicate" : "saved" }));
}

export async function mockSaveSetting(lineId: string, s: Setting) {
  const d = read();
  write({ ...d, settings: { ...d.settings, [lineId]: s } });
}

export async function mockSaveTemplate(lineId: string, t: Template) {
  const d = read();
  const rest = templatesOf(d, lineId).filter((x) => x.from_product !== t.from_product || x.to_product !== t.to_product);
  write({ ...d, templates: { ...d.templates, [lineId]: [...rest, t] } });
}

export async function mockLink(lineId: string, l: { project_id: string; from_product: string; to_product: string }) {
  const d = read();
  const title = `SMED: shorten changeover ${l.from_product || "?"} → ${l.to_product || "?"}`;
  write({ ...d, links: { ...d.links, [lineId]: [{ id: l.project_id, title, status: "idea", completed_on: null,
    from_product: l.from_product, to_product: l.to_product, check: null }, ...(d.links[lineId] ?? [])] } });
}
