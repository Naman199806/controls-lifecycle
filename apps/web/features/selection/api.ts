/** Selection services. Read-only toward plant systems. Offline (no API configured) they run on ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { listPlants } from "@/features/plants/api";
import { mockOps, type MockScenario } from "./mock";
import type { Requirement, RequirementProposal, SelectionOptions, SelectionPlant, SelectionResult } from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const never = <T,>() => new Promise<T>(() => {});

export async function listSelectionPlants(scenario: MockScenario = "data"): Promise<SelectionPlant[]> {
  if (!API_CONFIGURED) { await pause(100); return mockOps.plants(); }
  void scenario;
  return (await listPlants()).map((p) => ({ id: p.id, name: p.name }));
}

export async function getSelectionOptions(scenario: MockScenario = "data"): Promise<SelectionOptions> {
  if (!API_CONFIGURED) {
    if (scenario === "loading") return never();
    await pause(100);
    return mockOps.options();
  }
  return api.get<SelectionOptions>("/selection/options");
}

export async function proposeRequirement(text: string, scenario: MockScenario = "data"): Promise<RequirementProposal> {
  if (!API_CONFIGURED) { await pause(500); return mockOps.propose(text, scenario); }
  return api.post<RequirementProposal>("/selection/requirement", { body: { text } });
}

export async function matchParts(requirement: Requirement, plantId: string | null, scenario: MockScenario = "data"): Promise<SelectionResult> {
  if (!API_CONFIGURED) { await pause(300); return mockOps.match(requirement, plantId, scenario); }
  return api.post<SelectionResult>("/selection/match", { body: { requirement, plant_id: plantId, limit: 3 } });
}
