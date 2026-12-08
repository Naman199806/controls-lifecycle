/**
 * Robot section data (GET /machines/{id}/robot). Read-only toward robots: it lists what uploaded program,
 * summary and alarm-log exports say. Offline (no API configured) it returns a synthetic sample for robot cells.
 */
import { api, API_CONFIGURED } from "@/lib/api";
import type { Machine } from "@/lib/types";
import { mockRobotSection } from "./mock";
import type { RobotSection } from "./types";

export interface LoadedRobotSection {
  section: RobotSection;
  sample: boolean;
}

export async function getRobotSection(machine: Machine): Promise<LoadedRobotSection> {
  if (!API_CONFIGURED) return { section: mockRobotSection(machine), sample: true };
  return { section: await api.get<RobotSection>(`/machines/${encodeURIComponent(machine.id)}/robot`), sample: false };
}
