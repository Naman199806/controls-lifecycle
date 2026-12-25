/** Sample data for the offline build: an invented floor plan with one footprint per machine of the line. */
import type { ConfirmBody, Confirmed, Preview } from "./types";

const WIDTH = 30_000, DEPTH = 12_000;
const BACKGROUND = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${WIDTH} ${DEPTH}" fill="none" stroke="currentColor"><path class="wall" d="M200 200 ${WIDTH - 200} 200 ${WIDTH - 200} ${DEPTH - 200} 200 ${DEPTH - 200}Z"/><path d="M200 9000 ${WIDTH - 200} 9000"/></svg>`;

export const mockImport = {
  backgroundId: "0b000000-0000-4000-8000-000000000317",
  backgroundSvg: BACKGROUND,
  preview(machines: ReadonlyArray<{ id: string; name: string }>): Preview {
    return {
      source: "dxf", units: { name: "mm", source: "drawing", mm_per_unit: 1 }, needs: [], width_mm: WIDTH, height_mm: DEPTH,
      layers: [{ name: "MACHINES", entities: machines.length, role: "machine" }, { name: "WALLS", entities: 2, role: "background" }],
      items: machines.map((m, i) => {
        const x = 2000 + i * 5000, y = 4000;
        return {
          key: `item-${i + 1}`, kind: "machine" as const, layer: "MACHINES", block: null, name: m.name, path_mm: null, rotation_deg: 0,
          footprint_mm: [[x, y], [x + 3000, y], [x + 3000, y + 2000], [x, y + 2000]], height_mm: 2000, z_order: i, suggested: true,
          machine_id: m.id, machine_name: m.name, match: "exact" as const, score: 1,
        };
      }),
      machines_unmatched: [], background_svg: BACKGROUND, warnings: ["Sample data: an invented floor plan, not your file."],
    };
  },
  confirm(body: ConfirmBody): Confirmed {
    return {
      units: "mm", width_mm: body.width_mm, depth_mm: body.height_mm,
      items: body.items.map((i, z) => ({
        id: crypto.randomUUID(), kind: i.machine_id ? "machine" : (i.kind ?? "zone"), machine_id: i.machine_id ?? null, label: i.label ?? "",
        footprint: i.footprint_mm, height_mm: i.height_mm ?? 0, rotation_deg: i.rotation_deg ?? 0, z,
      })),
    };
  },
};
