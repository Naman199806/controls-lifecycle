/** The edit dialog's fields and calls for PM tasks and machines (brief 261). Tickets are in ticket-target.ts. */
import type { EditTarget, FieldDef } from "./edit-dialog";
import { applyEdit, previewEdit, type ApplyResult, type EditEntity, type EditValues } from "./api";
import { mergePlans } from "./logic";

export interface Person { id: string; name: string }

const pmValues = (v: Record<string, unknown>, people: Person[]): EditValues => ({
  ...("interval_days" in v ? { interval_days: v.interval_days as number } : {}),
  ...("interval_hours" in v ? { interval_hours: v.interval_hours as number } : {}),
  ...("owner" in v ? { owner: v.owner ? { user_id: String(v.owner), name: people.find((p) => p.id === v.owner)?.name ?? "Someone" } : null } : {}),
});

export function pmFields(people: Person[]): FieldDef[] {
  return [
    { key: "interval_days", label: "Interval (days)", kind: "number", min: 1, max: 3650, hint: "1 to 3650 days." },
    { key: "interval_hours", label: "Interval (operating hours)", kind: "number", min: 1, max: 200000, hint: "Operating hours, from a manual." },
    { key: "owner", label: "Owner", kind: "select", options: people.map((p) => ({ value: p.id, label: p.name })), clearLabel: "No owner",
      hint: "Who looks after the task. Racklore's own record; nothing is written to your CMMS." },
  ];
}

export function pmTarget(lineId: string, ids: string[], people: Person[]): EditTarget {
  const noun = { one: "PM task", many: "PM tasks" };
  return {
    title: "Change PM tasks", noun, count: ids.length, fields: pmFields(people),
    preview: (v) => previewEdit("pm_task", lineId, ids, pmValues(v, people)),
    apply: (v) => applyEdit("pm_task", lineId, ids, pmValues(v, people), noun.many),
  };
}

export const CRITICALITY_OPTIONS = [1, 2, 3, 4, 5].map((n) => ({ value: String(n), label: `${n} of 5${n === 5 ? " (most critical)" : n === 1 ? " (least)" : ""}` }));

/** Machines of one line (the server edits per line). */
export function machineTarget(lineId: string, ids: string[]): EditTarget {
  const noun = { one: "machine", many: "machines" };
  const values = (v: Record<string, unknown>): EditValues => ({ criticality: Number(v.criticality) });
  return {
    title: "Change machines", noun, count: ids.length, fields: [
      { key: "criticality", label: "Criticality", kind: "select", options: CRITICALITY_OPTIONS, hint: "How much a stop of this machine costs the line: 1 least, 5 most." },
    ],
    preview: (v) => previewEdit("machine", lineId, ids, values(v)),
    apply: (v) => applyEdit("machine", lineId, ids, values(v), noun.many),
  };
}
export type { EditEntity };

/** Machines picked on a list that spans lines: the server edits one line at a time, so each line is its own call and one Undo takes all back. */
export function machinesTarget(rows: { id: string; lineId: string }[]): EditTarget {
  const noun = { one: "machine", many: "machines" };
  const groups = [...Map.groupBy(rows, (r) => r.lineId)].map(([lineId, rs]) => ({ lineId, ids: rs.map((r) => r.id) }));
  const values = (v: Record<string, unknown>): EditValues => ({ criticality: Number(v.criticality) });
  return {
    title: "Change machines", noun, count: rows.length, fields: machineTarget("", []).fields,
    preview: async (v) => mergePlans(await Promise.all(groups.map((g) => previewEdit("machine", g.lineId, g.ids, values(v))))),
    apply: async (v) => {
      const done: ApplyResult[] = [];
      for (const g of groups) done.push(await applyEdit("machine", g.lineId, g.ids, values(v), noun.many));
      const undos = done.map((d) => d.undo).filter((u): u is () => Promise<string> => !!u);
      return {
        changed: done.reduce((n, d) => n + d.changed, 0), skipped: done.flatMap((d) => d.skipped),
        undo: undos.length ? async () => (await Promise.all(undos.map((u) => u()))).join(" ") : null,
      };
    },
  };
}
