/** The line map's two reads. Read-only: the published layout (brief 307) and the live line (brief 284). Offline (no API
 *  configured) both are sample data built from the line's sample machines. */
import { api, API_CONFIGURED } from "@/lib/api";
import { getLineLive } from "../live/api";
import type { LineLive } from "../live/types";
import { sampleLayout, withSampleBuffers } from "./mock";
import { sampleStates } from "./sample-line";
import type { CurrentLayout, Layout } from "./types";

type Machines = ReadonlyArray<{ id: string; name: string }>;

export async function getLayout(lineId: string, mockMachines: Machines): Promise<{ layout: Layout | null }> {
  if (!API_CONFIGURED) return { layout: mockMachines.length ? sampleLayout(mockMachines) : null };
  const r = await api.get<CurrentLayout>(`/lines/${encodeURIComponent(lineId)}/layout`);
  return { layout: r.layout };
}

/** Eight watched parameters per machine (the endpoint's most), so a buffer level is among them when one is mapped. */
export async function getMapLive(lineId: string, lineName: string, mockMachines: Machines): Promise<LineLive> {
  const live = await getLineLive(lineId, lineName, 8, [...mockMachines]);
  return API_CONFIGURED ? live : sampleStates(withSampleBuffers(live));
}
