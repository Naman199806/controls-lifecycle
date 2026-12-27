/** Pure: the plant in 3D (brief 342): where each line's plate, machines and conveyors stand, in metres. A line stands
 *  where the plant plan puts it; with no place it stands below the others, and the page says so. */
import { fitDrawing, outlineBox } from "./logic";
import type { PlantMap } from "./types";

export interface Box3 { x: number; z: number; w: number; d: number }
export interface PlantLine3 extends Box3 { id: string; name: string; machines: Box3[]; conveyors: Box3[] }
export interface PlantScene { width: number; depth: number; lines: PlantLine3[]; planned: boolean }

const SPARE: { w: number; d: number } = { w: 40_000, d: 14_000 };
const GAP = 6000;

export function plantScene(map: Pick<PlantMap, "lines" | "plan">): PlantScene {
  const placed = map.plan ? map.lines.filter((l) => l.footprint) : [];
  const rest = map.lines.filter((l) => !placed.includes(l));
  const boxes = new Map(placed.map((l) => [l.line_id, outlineBox(l.footprint!)]));
  let next = placed.length ? Math.max(...[...boxes.values()].map((b) => b.y + b.h), map.plan!.depth_mm) + GAP : GAP;
  for (const l of rest) {
    const size = l.drawing ? { w: l.drawing.width_mm, d: l.drawing.depth_mm } : SPARE;
    boxes.set(l.line_id, { x: GAP, y: next, w: size.w, h: size.d });
    next += size.d + GAP;
  }
  const lines = map.lines.map((l): PlantLine3 => {
    const box = boxes.get(l.line_id)!;
    const shapes = (l.drawing ? fitDrawing(box, l.drawing) : []).map((s) => {
      const xs = s.points.map((p) => p[0]), ys = s.points.map((p) => p[1]);
      const w = Math.max(...xs) - Math.min(...xs), d = Math.max(...ys) - Math.min(...ys);
      return { kind: s.kind, x: (box.x + Math.min(...xs) + w / 2) / 1000, z: (box.y + Math.min(...ys) + d / 2) / 1000, w: w / 1000, d: d / 1000 };
    });
    const only = (kind: string) => shapes.filter((s) => s.kind === kind).map(({ x, z, w, d }) => ({ x, z, w, d }));
    return {
      id: l.line_id, name: l.name, x: (box.x + box.w / 2) / 1000, z: (box.y + box.h / 2) / 1000, w: box.w / 1000, d: box.h / 1000,
      machines: only("machine"), conveyors: only("conveyor"),
    };
  });
  return {
    width: Math.max(1, ...lines.map((l) => l.x + l.w / 2)), depth: Math.max(1, ...lines.map((l) => l.z + l.d / 2)),
    lines, planned: placed.length > 0 && rest.length === 0,
  };
}
