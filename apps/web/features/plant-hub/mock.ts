/** Offline hub: the same sample lines as 219 and the same sample people as 223. Not from any real plant. */
import { FakeOrg } from "../org/fake";
import { seedDb } from "../plants/mock-db";
import { samplePlant } from "../rollup/mock";
import type { Hub, HubLine } from "./types";

const PLANTS = [{ id: "plant-akron", name: "Akron Assembly" }, { id: "plant-dayton", name: "Dayton Extrusion" },
  { id: "plant-toledo", name: "Toledo (new site)" }];
const ME = "u-dana.ortiz";

export function mockHub(plantId?: string): Hub {
  const org = new FakeOrg();
  const machines = seedDb().machines;
  const scope = PLANTS.filter((p) => !plantId || p.id === plantId);
  const lines: HubLine[] = scope.flatMap((plant) => samplePlant(plant.id).lines.map((l) => ({
    line_id: l.line_id, name: l.line_name, plant_id: plant.id, plant_name: plant.name,
    machines: machines.filter((m) => m.line_id === l.line_id).map((m) => ({ id: m.id, name: m.name })),
    owners: org.ownersOf("line", l.line_id).map((user_id) => {
      const d = org.departmentOf(user_id);
      return { user_id, name: org.view.positions.find((p) => p.user_id === user_id)?.name ?? "Unnamed",
        department_id: d?.id ?? null, department_key: d?.key ?? null, department_name: d?.name ?? null,
        can_open: org.canSee(ME, user_id) };
    }),
  })));
  const ids = new Set(scope.map((p) => p.id));
  return {
    me: ME, plants: PLANTS, current_plant_id: "plant-akron", lines,
    departments: org.view.departments.map((d) => ({ id: d.id, key: d.key, name: d.name,
      line_ids: lines.filter((l) => l.owners.some((o) => o.department_key === d.key)).map((l) => l.line_id) })),
    kpis: ids.has("plant-akron") ? [{ plant_id: "plant-akron", kpi_key: "cost_of_downtime", name: "Cost of downtime",
      unit: "cost", period_start: "2026-12-07", value: 42300, status: "live", feed_hint: "" }] : [],
    // "g-plant" is the sample plant goal of features/goals/mock; its cascade follows from it.
    goal_owner_ids: [...(ids.has("plant-akron") ? ["g-plant"] : []), ...scope.map((p) => p.id),
      ...org.view.positions.filter((p) => p.user_id && p.plant_id && ids.has(p.plant_id)).map((p) => p.user_id as string)],
  };
}
