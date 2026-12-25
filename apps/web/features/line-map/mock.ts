/** Sample layout for the offline build (no API configured): invented footprints for the line's sample machines, in the
 *  shape of GET /lines/{id}/layout. The page labels it as sample data. */
import type { LineLive, LiveParameter } from "../live/types";
import type { Layout, LayoutItem, LayoutLink } from "./types";

const PER_ROW = 10;
const PITCH_X = 5000, PITCH_Y = 6000, W = 3200, D = 2800, MARGIN = 2000;

const box = (x: number, y: number, w: number, h: number): [number, number][] => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];

function item(id: string, kind: LayoutItem["kind"], label: string, footprint: [number, number][], z: number,
  machine?: { id: string; name: string }): LayoutItem {
  return { id, kind, label, footprint, z, machine_id: machine?.id ?? null, machine_name: machine?.name ?? null, height_mm: kind === "machine" ? 2400 : 0, rotation_deg: 0, locked: false };
}

/** Machines in flow order, a conveyor between neighbours, rows of ten that snake back and forth. */
export function sampleLayout(machines: ReadonlyArray<{ id: string; name: string }>): Layout {
  const rows = Math.max(1, Math.ceil(machines.length / PER_ROW));
  const cols = Math.min(PER_ROW, Math.max(1, machines.length));
  const width = MARGIN * 2 + (cols - 1) * PITCH_X + W, depth = MARGIN * 2 + (rows - 1) * PITCH_Y + D;
  const at = (i: number) => {
    const row = Math.floor(i / PER_ROW), col = i % PER_ROW;
    return { x: MARGIN + (row % 2 ? cols - 1 - col : col) * PITCH_X, y: MARGIN + row * PITCH_Y };
  };
  const items: LayoutItem[] = [
    item("zone", "zone", "Sample line area", box(800, 800, width - 1600, depth - 1600), -10),
    item("wall", "wall", "Wall", box(0, 0, width, 200), 0),
  ];
  const links: LayoutLink[] = [];
  machines.forEach((m, i) => {
    const p = at(i);
    items.push(item(`item-${m.id}`, "machine", m.name, box(p.x, p.y, W, D), 2, m));
    if (i + 1 >= machines.length) return;
    const q = at(i + 1), y = p.y + D / 2;
    const path: [number, number][] = p.y === q.y
      ? [[p.x < q.x ? p.x + W : p.x, y], [p.x < q.x ? q.x : q.x + W, y]]
      : [[p.x + W / 2, p.y + D], [q.x + W / 2, q.y]];
    const b = { x: Math.min(path[0][0], path[1][0]), y: Math.min(path[0][1], path[1][1]) };
    items.push(item(`conveyor-${i}`, "conveyor", `Conveyor ${i + 1}`,
      p.y === q.y ? box(b.x, y - 300, Math.abs(path[1][0] - path[0][0]), 600) : box(b.x - 300, b.y, 600, q.y - p.y - D), 1));
    links.push({ id: `link-${i}`, from_item: `item-${m.id}`, to_item: `item-${machines[i + 1].id}`, kind: "product", buffer_units: 40, path });
  });
  return {
    version: 1, status: "published", current: true, note: "Sample data", restored_from: null, revision: 1, created_by: null,
    created_at: "2026-01-05T06:00:00Z", published_by: null, published_at: "2026-01-05T06:00:00Z", units: "mm",
    width_mm: width, depth_mm: depth, origin_x_mm: 0, origin_y_mm: 0, rotation_deg: 0, background: null, items, links,
  };
}

/** A made-up buffer level on every other machine, so the offline map shows both a filled buffer and one with no data. */
export function withSampleBuffers(live: LineLive, nowMs = Date.now()): LineLive {
  return {
    ...live,
    machines: live.machines.map((m, i) => {
      if (i % 2 || m.stale) return m;
      const value = 8 + ((Math.floor(nowMs / 10_000) + i * 7) % 28);
      const level: LiveParameter = { id: `${m.id}-buffer`, name: "Buffer level", unit: "units", status: "in_control", lsl: null, usl: null, last_value: value, last_ts: live.as_of, values: [] };
      return { ...m, parameters: [...m.parameters, level] };
    }),
  };
}

export const sampleMachines = (n: number) =>
  Array.from({ length: n }, (_, i) => ({ id: `sample-${i + 1}`, name: `Sample machine ${i + 1}` }));
