/** Onboarding calls (brief 228). Offline (no API configured) they run on the labelled sample in ./fake, kept in this
 *  browser so the flow can be left and resumed. */
import { API_CONFIGURED, api } from "@/lib/api";
import { answerGoal } from "@/features/goals/api";
import { freshState, isDepartmentKey, sampleOverview, type Choice, type SampleState } from "./fake";
import type { ChangeRequest, Champion, Funnel, InviteBatch, Overview, StepKey, TeamStatus, Template } from "./types";

const STATE = "racklore.welcome.v1";
const CHOICE = "racklore.welcome.as";
const pause = () => new Promise((r) => setTimeout(r, 60));
const read = <T,>(store: "localStorage" | "sessionStorage", key: string, empty: T): T => {
  try { const raw = window[store].getItem(key); return raw ? (JSON.parse(raw) as T) : empty; } catch { return empty; }
};
const write = (store: "localStorage" | "sessionStorage", key: string, v: unknown) => {
  try { window[store].setItem(key, JSON.stringify(v)); } catch { /* storage blocked: progress lasts for this page */ }
};

function choice(): Choice {
  const q = new URLSearchParams(window.location.search);
  const saved = read<Choice>("sessionStorage", CHOICE, { as: "production", noData: false, noGoals: false });
  const as = q.get("as");
  const next: Choice = {
    as: isDepartmentKey(as) ? as : saved.as,
    noData: q.has("data") ? q.get("data") === "none" : saved.noData,
    noGoals: q.has("goals") ? q.get("goals") === "none" : saved.noGoals,
  };
  write("sessionStorage", CHOICE, next);
  return next;
}

async function sample(change?: (s: SampleState) => void): Promise<Overview> {
  await pause();
  const c = choice();
  const all = read<Record<string, SampleState>>("localStorage", STATE, {});
  const state = { ...freshState(), ...all[c.as] };
  if (change) { change(state); write("localStorage", STATE, { ...all, [c.as]: state }); }
  return sampleOverview(c, state);
}

const post = (path: string, body?: unknown) => api.post<Overview>(path, body === undefined ? {} : { body });

export const getOverview = () => (API_CONFIGURED ? api.get<Overview>("/me/onboarding") : sample());
export const confirmPatch = () => API_CONFIGURED ? post("/me/onboarding/confirm") : sample((s) => { s.confirmed = true; s.skipped = s.skipped.filter((x) => x !== "patch"); });
export const seeNumbers = () => API_CONFIGURED ? post("/me/onboarding/numbers/seen") : sample((s) => { s.numbersSeen = true; });
export const skipStep = (step: StepKey, skipped = true) => API_CONFIGURED ? post("/me/onboarding/skip", { step, skipped })
  : sample((s) => { s.skipped = s.skipped.filter((x) => x !== step); if (skipped) s.skipped.push(step); });
export const requestChange = (body: { kind: string; note: string; target_id?: string; target_label?: string }) =>
  API_CONFIGURED ? post("/me/onboarding/change-requests", body) : sample((s) => { s.requests += 1; });
export const confirmAction = (note: string) => API_CONFIGURED ? post("/me/onboarding/action/confirm", { note }) : sample((s) => { s.step3 = true; });
export const startLaunch = (product: string, yourName: string) =>
  API_CONFIGURED ? post("/me/onboarding/launch", { product, your_name: yourName }) : sample((s) => { s.step3 = true; });
/** Offline there are no plant records to read, so "check again" takes the action as done. */
export const checkAction = () => API_CONFIGURED ? getOverview() : sample((s) => { s.step3 = true; });
export async function replyToGoal(id: string, accept: boolean, note: string): Promise<Overview> {
  if (!API_CONFIGURED) return sample((s) => { s.answered.push(id); });
  await answerGoal(id, accept, note);
  return getOverview();
}

// ---- admin, manager and champion views ----

const SAMPLE_STATUS: TeamStatus[] = [
  ["u-1", "Alex Gray", "Operator", "production", "Production", true, true, true, 0],
  ["u-2", "Devon Price", "Maintenance technician", "maintenance", "Maintenance and reliability", true, true, false, 1],
  ["u-3", "Skyler Ng", "Quality engineer", "quality", "Quality", true, false, false, 0],
].map(([person_id, name, title, department_key, department, invited, signed_in, step3, nudges_sent]) =>
  ({ person_id, name, title, department_key, department, plant_id: "plant-akron", invited, signed_in, step3, nudges_sent }) as TeamStatus);

export const getStatus = async () => API_CONFIGURED ? api.get<TeamStatus[]>("/onboarding/status") : SAMPLE_STATUS;
export const getFunnel = async (): Promise<Funnel[]> => API_CONFIGURED ? api.get<Funnel[]>("/onboarding/funnel") : [
  { department_key: "production", name: "Production", invited: 6, signed_in: 5, step3: 4, step3_24h: 3 },
  { department_key: "maintenance", name: "Maintenance and reliability", invited: 4, signed_in: 3, step3: 1, step3_24h: 1 },
  { department_key: "quality", name: "Quality", invited: 3, signed_in: 1, step3: 0, step3_24h: 0 },
];
export async function sendInvites(body: { department_key: string | null; plant_id: string | null; channel: "email" | "link" }): Promise<InviteBatch> {
  if (API_CONFIGURED) return api.post<InviteBatch>("/onboarding/invites", { body });
  const picked = SAMPLE_STATUS.filter((p) => !p.signed_in && (!body.department_key || p.department_key === body.department_key));
  return { already_in: 0, no_email: 0, emailed: body.channel === "email", invited: picked.map((p) => ({
    person_id: p.person_id, name: p.name, email: "person@sample.example", reason: `Maria added you as ${p.title} in ${p.department}`,
    path: "/invite/sample-token?w=1", champion: false })) };
}
export const getChangeRequests = async () => API_CONFIGURED ? api.get<ChangeRequest[]>("/onboarding/change-requests") : [];
export const resolveRequest = (id: string, status: "done" | "dismissed") =>
  api.post<void>(`/onboarding/change-requests/${encodeURIComponent(id)}`, { body: { status } });
export const getChampions = async () => API_CONFIGURED ? api.get<Champion[]>("/onboarding/champions") : [];
export const setChampion = async (plant_id: string, department_key: string, person_id: string | null) =>
  API_CONFIGURED ? api.put<Champion[]>("/onboarding/champions", { body: { plant_id, department_key, person_id } }) : [];
export const getTemplates = async (plantId: string): Promise<Template[]> =>
  API_CONFIGURED ? api.get<Template[]>(`/plants/${encodeURIComponent(plantId)}/onboarding-templates`)
    : sampleOverview(choice(), freshState()).templates;
export const saveTemplate = async (plantId: string, t: Template) =>
  API_CONFIGURED ? api.put<Template>(`/plants/${encodeURIComponent(plantId)}/onboarding-templates/${encodeURIComponent(t.key)}`,
    { body: { title: t.title, sections: t.sections } }) : t;
