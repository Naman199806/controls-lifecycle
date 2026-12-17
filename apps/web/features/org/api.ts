/** Org chart calls (brief 223). Offline (no API configured) they run on the labelled sample in ./fake. */
import { API_CONFIGURED, api } from "@/lib/api";
import { sampleView } from "./fake";
import { addDottedTo, movePlan, planView, POSITION_PREFIX, removeDottedFrom, type PlanView } from "./chart-logic";
import { canMove, health, validateCsv } from "./logic";
import type { Health, HistoryItem, ImportPreview, LinkRef, OrgView, PositionInput, PositionView } from "./types";

const enc = encodeURIComponent;
const pause = () => new Promise((r) => setTimeout(r, 80));
let sample: OrgView | null = null;
const mock = () => (sample ??= sampleView());
let seq = 0;

type Ref = { kind: string; target_id: string };

const seat = (id: string): PositionView => {
  const p = mock().positions.find((x) => x.id === id);
  if (!p) throw new Error("That position no longer exists.");
  return p;
};
const label = (id: string) => {
  const t = mock().targets;
  return [...t.lines, ...t.machines, ...t.projects, ...t.teams, ...mock().departments].find((x) => x.id === id)?.name ?? id;
};
const relabel = (items: Ref[]): LinkRef[] => items.map((i) => ({ ...i, label: label(i.target_id) }));
function refreshManagers() {
  const all = mock().positions;
  for (const p of all) p.manager_name = all.find((x) => x.id === p.reports_to_position_id)?.name ?? null;
}

function change(p: PositionView, c: PositionInput) {
  if (c.title) p.title = c.title;
  if (c.level) p.level = c.level;
  if (c.department !== undefined) p.department_id = c.department ? `dept-${c.department}` : null;
  if (c.plant_id !== undefined) p.plant_id = c.plant_id;
  if (c.vacate) Object.assign(p, { user_id: null, name: null, email: null, joined: null });
  else if (c.email) Object.assign(p, { user_id: `u-${c.email}`, email: c.email, name: c.name || null, joined: false });
}

function addSeat(input: PositionInput & { title: string; reports_to_position_id?: string | null }): string {
  const id = `p-new-${++seq}`;
  const p: PositionView = {
    id, user_id: null, name: null, email: null, joined: null, title: input.title, department_id: null, plant_id: null,
    level: "individual", reports_to_position_id: input.reports_to_position_id ?? null, manager_name: null, dotted_lines: [], owns: [],
  };
  change(p, input);
  mock().positions.push(p);
  refreshManagers();
  return id;
}

export async function getOrg(): Promise<OrgView> {
  if (!API_CONFIGURED) { await pause(); return structuredClone(mock()); }
  return api.get<OrgView>("/org");
}

export async function getHealth(): Promise<Health> {
  if (!API_CONFIGURED) { await pause(); const m = mock(); return health(m.positions, m.targets.lines, m.targets.machines); }
  return api.get<Health>("/org/health");
}

export async function getHistory(userId: string): Promise<HistoryItem[]> {
  if (!API_CONFIGURED) return [];
  return (await api.get<{ items: HistoryItem[] }>(`/org/people/${enc(userId)}/history`)).items;
}

export async function createPosition(input: PositionInput & { title: string; reports_to_position_id?: string | null }): Promise<string> {
  if (!API_CONFIGURED) { await pause(); return addSeat(input); }
  return (await api.post<{ id: string }>("/org/positions", { body: input })).id;
}

export async function updatePosition(id: string, input: PositionInput): Promise<void> {
  if (!API_CONFIGURED) { await pause(); change(seat(id), input); refreshManagers(); return; }
  await api.patch(`/org/positions/${enc(id)}`, { body: input });
}

export async function movePosition(id: string, reportsTo: string | null): Promise<void> {
  if (!API_CONFIGURED) {
    await pause();
    if (!canMove(mock().positions, id, reportsTo)) throw new Error("That would make a reporting loop.");
    seat(id).reports_to_position_id = reportsTo;
    refreshManagers();
    return;
  }
  await api.post(`/org/positions/${enc(id)}/move`, { body: { reports_to_position_id: reportsTo } });
}

export async function removePosition(id: string): Promise<void> {
  if (!API_CONFIGURED) {
    await pause();
    const gone = seat(id);
    for (const p of mock().positions) if (p.reports_to_position_id === id) p.reports_to_position_id = gone.reports_to_position_id;
    mock().positions = mock().positions.filter((p) => p.id !== id);
    refreshManagers();
    return;
  }
  await api.delete(`/org/positions/${enc(id)}`);
}

export async function setDotted(id: string, items: Ref[]): Promise<void> {
  if (!API_CONFIGURED) { await pause(); seat(id).dotted_lines = relabel(items); return; }
  await api.put(`/org/positions/${enc(id)}/dotted-lines`, { body: { items: items.map((i) => ({ target_kind: i.kind, target_id: i.target_id })) } });
}

export async function setOwnership(id: string, items: Ref[]): Promise<void> {
  if (!API_CONFIGURED) { await pause(); seat(id).owns = relabel(items); return; }
  await api.put(`/org/positions/${enc(id)}/ownership`, { body: { items: items.map(({ kind, target_id }) => ({ kind, target_id })) } });
}

export async function setDepartment(key: string, input: { name?: string; hidden?: boolean; plant_id?: string | null }): Promise<void> {
  if (!API_CONFIGURED) {
    await pause();
    const d = mock().departments.find((x) => x.key === key);
    if (d) Object.assign(d, { name: input.name ?? d.name, hidden: input.hidden ?? d.hidden });
    return;
  }
  await api.put(`/org/departments/${enc(key)}`, { body: input });
}

const offlinePreview = (csv: string): ImportPreview => {
  const m = mock();
  return validateCsv(csv, { departments: m.departments, ...m.targets, positions: m.positions });
};

export async function previewImport(csv: string): Promise<ImportPreview> {
  if (!API_CONFIGURED) { await pause(); return offlinePreview(csv); }
  return api.post<ImportPreview>("/org/import/preview", { body: { csv } });
}

export async function applyImport(csv: string): Promise<{ created: number; updated: number }> {
  if (!API_CONFIGURED) {
    await pause();
    const preview = offlinePreview(csv);
    if (!preview.ok) throw new Error("The file has errors. Preview it, fix them and try again.");
    const m = mock();
    const find = (email: string | null) => m.positions.find((p) => p.email?.toLowerCase() === email);
    let created = 0;
    for (const r of preview.rows) {
      const plant = m.targets.plants.find((p) => p.name === r.plant)?.id ?? null;
      const input = { title: r.title, department: r.department, plant_id: plant };
      const found = find(r.email);
      if (found) change(found, input);
      else { addSeat({ ...input, email: r.email, name: r.name ?? undefined }); created++; }
    }
    for (const r of preview.rows) {
      const p = find(r.email) as PositionView;
      p.reports_to_position_id = r.manager_email ? find(r.manager_email)?.id ?? null : null;
      p.dotted_lines = relabel(r.dotted.map((d) => ({
        kind: d.kind, target_id: [...m.targets.lines, ...m.targets.projects].find((x) => x.name === d.label)?.id ?? d.label,
      })));
    }
    refreshManagers();
    return { created, updated: preview.rows.length - created };
  }
  return api.post<{ created: number; updated: number }>("/org/import/apply", { body: { csv } });
}

// ---- the chart: drag to move, undo, dotted lines (brief 247) --------------------------------------------------------

/** What a move would do, from the server (it owns the loop rule); offline from the same rule in chart-logic. */
export async function getMovePlan(id: string, to: string | null): Promise<PlanView> {
  if (!API_CONFIGURED) { await pause(); return planView(movePlan(mock().positions, id, to)); }
  return api.get<PlanView>(`/org/positions/${enc(id)}/move-preview${to ? `?to=${enc(to)}` : ""}`);
}

/** Put a position back under `from`. The server allows it for ten minutes after the move, and only if nothing moved it since. */
export async function undoMove(id: string, from: string | null): Promise<void> {
  if (!API_CONFIGURED) { await pause(); await movePosition(id, from); return; }
  await api.post(`/org/positions/${enc(id)}/move/undo`, { body: {} });
}

export async function addDottedLine(id: string, ref: { kind: string; target_id: string }, name: string): Promise<void> {
  if (!API_CONFIGURED) {
    await pause();
    if (ref.target_id === `${POSITION_PREFIX}${id}`) throw new Error("A dotted line to oneself is not a line.");
    seat(id).dotted_lines = addDottedTo(seat(id).dotted_lines, ref, name);
    return;
  }
  await api.post(`/org/positions/${enc(id)}/dotted-lines/add`, { body: { target_kind: ref.kind, target_id: ref.target_id } });
}

export async function removeDottedLine(id: string, kind: string, targetId: string): Promise<void> {
  if (!API_CONFIGURED) { await pause(); seat(id).dotted_lines = removeDottedFrom(seat(id).dotted_lines, kind, targetId); return; }
  await api.post(`/org/positions/${enc(id)}/dotted-lines/remove`, { body: { target_kind: kind, target_id: targetId } });
}
