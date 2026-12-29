/** Which source a line's numbers come from, and the choice of the export (brief 373). The choice is kept in Racklore
 *  only; nothing goes to a plant system. Offline: one synthetic sample on the demo line, changed in memory only. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "@/lib/api/schema";

export type DataSource = components["schemas"]["DataSourceOut"];
export interface ChoiceBody { from: string; to: string; reason: string; name: string }

const path = (lineId: string, tail = "") => `/lines/${encodeURIComponent(lineId)}/data-source${tail}`;
const offline: DataSource["choices"] = [];

function sample(lineId: string, start: string, end: string): DataSource {
  const a = new Date(start).getTime(), b = new Date(end).getTime();
  const cut = new Date(a + (b - a) / 3).toISOString();
  return {
    line_id: lineId, start, end, source: "both", export_present: true, choices: [...offline],
    stretches: [
      { source: "export", start, end: cut, chosen: offline.some((c) => !c.undone_at) },
      { source: "live", start: cut, end, chosen: false },
    ],
  };
}

export async function getDataSource(lineId: string, from: string, to: string): Promise<DataSource | null> {
  if (!API_CONFIGURED) return lineId === "line-a1" ? sample(lineId, from, to) : null;
  return api.get<DataSource>(path(lineId), { query: { from, to } });
}

export async function chooseExport(lineId: string, body: ChoiceBody): Promise<void> {
  if (!API_CONFIGURED) {
    offline.unshift({ id: `sample-${offline.length + 1}`, start: body.from, end: body.to, reason: body.reason,
      name: body.name, at: new Date().toISOString() });
    return;
  }
  await api.post(path(lineId, "/choices"), { body });
}

export async function undoChoice(lineId: string, id: string, name: string): Promise<void> {
  if (!API_CONFIGURED) {
    const c = offline.find((x) => x.id === id);
    if (c) { c.undone_at = new Date().toISOString(); c.undone_by = name; }
    return;
  }
  await api.post(path(lineId, `/choices/${encodeURIComponent(id)}/undo`), { body: { name } });
}
