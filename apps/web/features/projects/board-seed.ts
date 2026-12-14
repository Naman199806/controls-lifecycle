/** Synthetic demo boards (offline only) on the sample projects of ./mock. Nothing here is customer data. */
import { buildFromTemplate } from "./templates";
import type { BoardData, Item, StatusPost } from "./board-types";
import type { StoredBoard } from "./board-store";

const item = (projectId: string, n: number, o: Partial<Item> & Pick<Item, "title" | "status">): Item => ({
  id: `${projectId}-i${n}`, project_id: projectId, ticket_id: null, owner_name: null, assignee_name: null, team: "", kind: "task", priority: "normal",
  line_id: null, machine_id: null, start_on: null, due_on: null, milestone_id: null, estimate_h: null, cost: null, custom: {}, position: n, ...o,
});

export function seedBoards(): Record<string, StoredBoard> {
  const guard = "prj-guard";
  const g = buildFromTemplate("blank", null, null).config;
  const guardBoard: StoredBoard = {
    project_id: guard, title: "Guard door fixture", goal: "Stop the guard door nuisance trips on the cap press so the line runs a full shift.",
    board: { ...g, line_ids: [], statuses: [{ key: "todo", label: "To do", wip: null, done: false }, { key: "doing", label: "Doing", wip: 2, done: false }, { key: "done", label: "Done", wip: null, done: true }] },
    items: [
      item(guard, 1, { title: "Machine the fixture", status: "doing", owner_name: "Erin Walsh", start_on: "2026-11-30", due_on: "2026-12-02", estimate_h: 6, cost: 450, team: "Maintenance" }),
      item(guard, 2, { title: "Cap press guard interlock re-test", status: "done", ticket_id: "seed-6", due_on: "2026-11-25" }),
      item(guard, 3, { title: "Replace worn encoder cable on cap press", status: "doing", ticket_id: "seed-1", start_on: "2026-12-04", due_on: "2026-12-06", cost: 120 }),
      item(guard, 4, { title: "Order spare door switches", status: "todo", owner_name: "Erin Walsh", due_on: "2026-12-15", estimate_h: 1, cost: 300, team: "Maintenance" }),
      item(guard, 5, { title: "Train the shift on the new latch", status: "todo", start_on: "2026-12-16", due_on: "2026-12-18", estimate_h: 2, team: "Operations" }),
    ],
    views: [], posts: [{ id: "post-1", health: "at_risk", note: "Fixture is late and over budget; switches arrive next week.", author_name: "Erin Walsh", created_at: "2026-12-07T10:00:00Z" } satisfies StatusPost],
  };
  const ret = "prj-ret";
  const s = buildFromTemplate("changeover", "2027-03-01", "2027-06-30");
  const retBoard: StoredBoard = {
    project_id: ret, title: "ControlLogix 5580 migration, line 2", goal: "Move line 2 to ControlLogix 5580 without a stop longer than the planned window.",
    board: { ...s.config, line_ids: [] },
    items: s.items.map((i, n) => item(ret, n + 1, { title: i.title, status: i.status, start_on: i.start_on, due_on: i.due_on, kind: i.kind, priority: i.priority })),
    views: [], posts: [],
  };
  return { [guard]: guardBoard, [ret]: retBoard };
}
export type { BoardData };
