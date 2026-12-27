/** Offline stand-in for the try-a-change routes. Sample data; loaded only when no API is configured. */
import { createProject, getProject } from "@/features/projects/api";
import { DEMO_TRIES } from "./try-demo";
import type { ProjectEstimate, TryIn, TryOut } from "./try-types";

export function mockTry(b: TryIn): TryOut | null {
  const same = (t: TryOut) => t.station_key === b.machine_id && t.kind === b.kind
    && t.amount === (b.kind === "more_buffer" ? b.parts : b.percent);
  const want = b.reason?.trim().toLowerCase();
  const hit = DEMO_TRIES.filter(same).find((t) => !want
    || (t.reason ?? "").toLowerCase() === want || (t.reason ?? "").toLowerCase().startsWith(`${want} `));
  return hit ? structuredClone(hit) : null;
}

const kept = new Map<string, TryOut>();

export async function mockKeep(lineId: string, a: TryOut, title: string, owner: string): Promise<{ project_id: string }> {
  const p = await createProject(lineId, { title, owner_name: owner, kind: "improvement", status: "planned",
    kpi: "oee", kpi_target: 75, machine_ids: [a.station_key] });
  kept.set(p.id, a);
  return { project_id: p.id };
}

export async function mockEstimate(projectId: string): Promise<ProjectEstimate> {
  const p = await getProject(projectId);
  const a = kept.get(projectId);
  if (!a?.estimate) {
    return { made_at: null, station_name: null, reason: null, kind: null, amount: null, estimate: null, basis: null,
      assumed: [], measured: null, judged: "not_measured" };
  }
  const i = p.status === "done" ? p.result?.impact : null;
  const d = i?.delta_points ?? null;
  const { p10, p90 } = a.estimate.oee_points;
  return {
    made_at: "2026-12-08T09:00:00Z", station_name: a.station_name, reason: a.reason, kind: a.kind, amount: a.amount,
    estimate: a.estimate, basis: a.basis, assumed: a.assumed,
    measured: i ? { label: i.label, delta_points: d, reason: i.reason, before_start: i.before.start,
      before_end: i.before.end, after_start: i.after.start, after_end: i.after.end } : null,
    judged: d == null ? "not_measured" : d < p10 ? "below" : d > p90 ? "above" : "inside",
  };
}
