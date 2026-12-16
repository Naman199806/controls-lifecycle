"use client";
/** KPI library service (brief 224). With the API configured every call goes to services/api routes/kpi_library.py; offline it
 *  runs on the labelled sample in ./mock. Every number is computed by fixed rules on the server. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockKpis } from "./mock";
import type { CustomIn, Detail, KpiDef, Library, Preview } from "./types";

export { API_CONFIGURED as KPI_USE_API };
const enc = encodeURIComponent;

export const kpiLibrary = {
  library: (): Promise<Library> => (API_CONFIGURED ? api.get("/kpi-library") : mockKpis.library()),
  detail: (key: string, ownerId?: string): Promise<Detail> =>
    API_CONFIGURED ? api.get(`/kpi-library/${enc(key)}`, { query: { owner_id: ownerId } }) : mockKpis.detail(key),
  preview: (body: CustomIn): Promise<Preview> => (API_CONFIGURED ? api.post("/kpi-library/custom/preview", { body }) : mockKpis.preview(body)),
  create: (body: CustomIn): Promise<KpiDef> => (API_CONFIGURED ? api.post("/kpi-library/custom", { body }) : mockKpis.create(body)),
  remove: async (key: string): Promise<void> => {
    if (!API_CONFIGURED) return mockKpis.remove(key);
    await api.delete(`/kpi-library/custom/${enc(key)}`);
  },
  refresh: async (): Promise<void> => { await api.post("/kpi-library/refresh"); },
};
