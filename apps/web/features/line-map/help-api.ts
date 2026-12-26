/** The machine card's calls (brief 344): services/api routes/machine_help.py. Offline build (no API configured): sample
 *  data from ./help-mock, labelled on the screen. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "@/lib/api/schema";
import type { HelpSender } from "./help-logic";
import { mockHelp, mockHelpSender, mockLineOnIt, type Hint } from "./help-mock";

type S = components["schemas"];
export type Help = S["HelpOut"];
export type HelpHistory = S["HelpHistoryOut"];
export type HelpStep = S["HelpStepOut"];
export type OnIt = S["OnItOut"];

const at = (machineId: string, path: string) => `/machines/${encodeURIComponent(machineId)}/${path}`;

export async function getHelp(machineId: string, hint: Hint): Promise<Help> {
  if (!API_CONFIGURED) return mockHelp(machineId, hint);
  return api.get<Help>(at(machineId, "help"));
}

export async function getLineOnIt(lineId: string): Promise<OnIt[]> {
  if (!API_CONFIGURED) return mockLineOnIt();
  return (await api.get<S["LineOnItOut"]>(`/lines/${encodeURIComponent(lineId)}/on-it`)).claims;
}

export const sender: HelpSender = API_CONFIGURED ? {
  take: (id, body) => api.post<S["OnItTakeOut"]>(at(id, "on-it"), { body }),
  release: (id, body) => api.post(at(id, "on-it/release"), { body }),
  fix: (id, body) => api.post<S["MapTicketOut"]>(at(id, "fix"), { body }),
  ask: (id, body) => api.post<S["MapTicketOut"]>(at(id, "ask"), { body }),
} : mockHelpSender;
