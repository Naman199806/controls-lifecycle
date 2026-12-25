/** Sample data for the offline build only (?surround=1): an invented aisle, guard, columns and door on the sample
 *  layout, so the 3D view's surroundings can be seen and checked without a plant's drawing (brief 339). */
import { mockImport } from "../layout-import/mock";
import type { Layout, LayoutItem } from "../line-map/types";

const box = (x: number, y: number, w: number, d: number): [number, number][] => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];
const item = (id: string, kind: "zone" | "wall", label: string, footprint: [number, number][], height_mm = 0): LayoutItem =>
  ({ id: `sample-surround-${id}`, kind, label, footprint, z: -5, machine_id: null, machine_name: null, height_mm, rotation_deg: 0, locked: false });

export function withSampleSurroundings(layout: Layout, drawing: boolean): Layout {
  const { width_mm: width, depth_mm: depth } = layout;
  const machines = layout.items.filter((i) => i.kind === "machine");
  const guarded = machines[Math.min(4, machines.length - 1)];
  const [gx, gy] = guarded ? guarded.footprint[0] : [2000, 2000];
  return {
    ...layout,
    // The import screen's invented floor plan behind it, for a line about its size.
    background: drawing ? { document_id: mockImport.backgroundId, x_mm: 0, y_mm: 0, rotation_deg: 0, mm_per_unit: width / 30_000 } : layout.background,
    items: [
      ...layout.items,
      item("aisle", "zone", "Sample aisle", box(2000, depth - 1800, width - 4000, 1400)),
      item("guard", "zone", "Sample guard fence", box(gx - 500, gy - 500, 4200, 3800)),
      ...[0.25, 0.5, 0.75].map((k, i) => item(`column-${i}`, "wall", "Sample column", box(width * k, depth - 1300, 400, 400), 3500)),
      item("door", "wall", "Sample door", box(width * 0.62, -50, 1200, 300), 2100),
    ],
  };
}
