"use client";
/** Health from facts and the weekly update (brief 238). With an API the rule runs on the server
 *  (routes/project_health.py); the offline demo applies the same rule to the sample projects. */
import { useEffect, useState } from "react";
import { api, API_CONFIGURED } from "@/lib/api";
import { getProject } from "@/features/projects/api";
import { useAllBoards } from "@/features/projects/board-store";
import type { ProjectDetail } from "@/features/projects/types";
import { useTickets, useToday } from "@/features/tickets/store";
import { assess, type Health, type HealthValue } from "./rule";

export { API_CONFIGURED as HEALTH_USES_API };

export interface HealthInfo extends Health {
  next_milestone: { title: string; due_date: string } | null;
  kpi: { label: string; unit: string; previous: number; latest: number } | null;
}
export interface WeeklyUpdate { week_start: string; health: HealthValue; body: string; edited: boolean; posted_at: string | null }

const enc = encodeURIComponent;

async function fetchHealth(ids: string[]): Promise<Record<string, HealthInfo>> {
  const out: Record<string, HealthInfo> = {};
  for (let i = 0; i < ids.length; i += 200) {
    const query = ids.slice(i, i + 200).map((id) => `ids=${enc(id)}`).join("&");
    const r = await api.get<{ items: (HealthInfo & { project_id: string })[] }>(`/project-health?${query}`);
    for (const x of r.items) out[x.project_id] = x;
  }
  return out;
}

/** Health per project id. `version` changes when something on screen changed, so it is asked again. */
export function useHealth(ids: string[], version = ""): Record<string, HealthInfo> {
  const key = ids.join(",");
  const boards = useAllBoards(API_CONFIGURED ? [] : ids);
  const { tickets } = useTickets();
  const today = useToday();
  const [server, setServer] = useState<Record<string, HealthInfo>>({});
  const [details, setDetails] = useState<ProjectDetail[]>([]);
  useEffect(() => {
    const want = key.split(",").filter(Boolean);
    let live = true;
    // Health is extra information beside a project: if it cannot be read, no badge is shown.
    if (API_CONFIGURED) fetchHealth(want).then((v) => { if (live) setServer(v); }).catch(() => {});
    else void Promise.all(want.map((id) => getProject(id).catch(() => null))).then((got) => { if (live) setDetails(got.filter((p): p is ProjectDetail => !!p)); });
    return () => { live = false; };
  }, [key, version]);
  if (API_CONFIGURED) return server;
  if (!today) return {};
  const byId = new Map(tickets.map((t) => [t.id, t]));
  return Object.fromEntries(details.map((p) => {
    const board = boards[p.id];
    const updates = [p.created_at, ...(board?.posts ?? []).map((x) => x.created_at), ...p.updates.filter((u) => u.kind !== "status").map((u) => u.created_at)].sort();
    const got = assess({
      status: p.status, due: p.due_date, today, last_update: updates[updates.length - 1].slice(0, 10),
      milestones: p.milestones.map((m) => ({ id: m.id, title: m.title, due: m.due_date, done_on: m.done_on })),
      tickets: (board?.items ?? []).flatMap((i) => {
        const t = i.ticket_id ? byId.get(i.ticket_id) : undefined;
        return t ? [{ number: Number(String(t.number).replace(/\D/g, "")), milestone_id: i.milestone_id, status: t.status, item_status: i.status, due_on: t.due_on ?? i.due_on }] : [];
      }),
    });
    const next = p.milestones.find((m) => !m.done_on && m.due_date >= today);
    return [p.id, { ...got, next_milestone: next ? { title: next.title, due_date: next.due_date } : null, kpi: null } satisfies HealthInfo];
  }));
}

export async function getWeeklyUpdate(id: string): Promise<WeeklyUpdate | null> {
  return (await api.get<{ update: WeeklyUpdate | null }>(`/projects/${enc(id)}/weekly-update`)).update;
}
export const saveWeeklyUpdate = (id: string, u: WeeklyUpdate) =>
  api.put<WeeklyUpdate>(`/projects/${enc(id)}/weekly-update`, { body: { week_start: u.week_start, body: u.body, health: u.health } });
export const postWeeklyUpdate = (id: string, weekStart: string, author: string) =>
  api.post<WeeklyUpdate>(`/projects/${enc(id)}/weekly-update/post`, { body: { week_start: weekStart, author_name: author } });
