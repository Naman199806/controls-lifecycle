/** Changeover services (brief 216): routes/changeovers.py with the API configured, the sample in ./mock without one.
 *  Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS. */
import { api as http, API_CONFIGURED } from "@/lib/api";
import { mockFloor, mockLink, mockOverview, mockSaveSetting, mockSaveTemplate, mockSync } from "./mock";
import type { Floor, Op, OpResult, Overview, Setting, Template } from "./types";

export const isSampleMode = () => !API_CONFIGURED;
const enc = encodeURIComponent;
const base = (lineId: string) => `/lines/${enc(lineId)}/changeovers`;

export const changeovers = {
  overview: async (lineId: string): Promise<Overview> => (API_CONFIGURED ? http.get<Overview>(base(lineId)) : mockOverview(lineId)),
  floor: async (lineId: string, lineName: string): Promise<Floor> => (API_CONFIGURED ? http.get<Floor>(`${base(lineId)}/floor`) : mockFloor(lineId, lineName)),
  saveSetting: async (lineId: string, body: Setting) => (API_CONFIGURED ? http.put(`${base(lineId)}/settings`, { body }) : mockSaveSetting(lineId, body)),
  saveTemplate: async (lineId: string, body: Template) => (API_CONFIGURED ? http.put(`${base(lineId)}/templates`, { body }) : mockSaveTemplate(lineId, body)),
  linkProject: async (lineId: string, body: { project_id: string; from_product: string; to_product: string }) =>
    API_CONFIGURED ? http.post(`${base(lineId)}/projects`, { body }) : mockLink(lineId, body),
  sync: async (items: Op[]): Promise<OpResult[]> =>
    API_CONFIGURED ? (await http.post<{ results: OpResult[] }>("/changeovers/sync", { body: { items } })).results : mockSync(items),
};
