/** Goals client (brief 225). Offline (no API configured) it runs on the sample in ./mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import { sample } from "./mock";
import type { CheckIn, Detail, Goal, GoalList, Health, Meta, NewGoal, Scorecard } from "./types";

const offline = async <T>(fn: () => T): Promise<T> => { await new Promise((r) => setTimeout(r, 80)); return fn(); };
const at = (id: string) => `/goals/${encodeURIComponent(id)}`;

export const getMeta = () => (API_CONFIGURED ? api.get<Meta>("/goals/meta") : offline(sample.meta));
export const listGoals = (periodId?: string) =>
  API_CONFIGURED ? api.get<GoalList>("/goals", { query: { period: periodId || undefined } }) : offline(sample.list);
export const getGoal = (id: string) => (API_CONFIGURED ? api.get<Detail>(at(id)) : offline(() => sample.detail(id)));
export const createGoal = (body: NewGoal) => (API_CONFIGURED ? api.post<Goal>("/goals", { body }) : offline(() => sample.create(body)));
export const answerGoal = (id: string, accept: boolean, note: string) =>
  API_CONFIGURED ? api.post<Goal>(`${at(id)}/respond`, { body: { accept, note } }) : offline(() => sample.respond(id, accept, note));
export const changeGoal = (id: string, body: { target?: number; note?: string }) =>
  API_CONFIGURED ? api.put<Goal>(at(id), { body }) : offline(() => sample.edit(id, body));
export const checkIn = (id: string, health: Health, note: string) =>
  API_CONFIGURED ? api.post<CheckIn>(`${at(id)}/checkins`, { body: { health, note } }) : offline(() => sample.checkIn(id, health, note));
export const saveSettings = (body: Meta["settings"]) =>
  API_CONFIGURED ? api.put("/goal-settings", { body }) : offline(() => sample.settings(body));
export const closePeriod = (id: string) => (API_CONFIGURED ? api.post(`/goal-periods/${id}/close`) : offline(() => null));
export const copyForward = async (from: string, nextDay: string) => {
  if (!API_CONFIGURED) return offline(() => ({ copied: 0 }));
  const to = await api.post<{ id: string }>("/goal-periods", { body: { day: nextDay } });
  return api.post<{ copied: number }>(`/goal-periods/${from}/copy`, { body: { to_period_id: to.id } });
};
export const getScorecard = () => (API_CONFIGURED ? api.get<Scorecard>("/me/scorecard") : offline(sample.scorecard));
