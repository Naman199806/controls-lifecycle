/** Spares services. Offline (no API configured) they run on the browser-only mock in ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { listPlants } from "@/features/plants/api";
import { mockOps, type MockScenario } from "./mock";
import type { SparePlant, SparesRecommendations } from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const MAX_PAGES = 20;

export const isMockMode = () => !API_CONFIGURED;

export async function listSparePlants(scenario: MockScenario = "data"): Promise<SparePlant[]> {
  if (!API_CONFIGURED) {
    if (scenario === "loading") return new Promise(() => {});
    await pause(120);
    return mockOps.plants();
  }
  return (await listPlants()).map((p) => ({ id: p.id, name: p.name }));
}

/** Every recommendation for the plant, most urgent first (follows next_cursor; totals cover the plant). */
export async function getRecommendations(plantId: string, scenario: MockScenario = "data"): Promise<SparesRecommendations> {
  if (!API_CONFIGURED) {
    if (scenario === "loading") return new Promise(() => {});
    await pause(200);
    return mockOps.recommendations(plantId, scenario);
  }
  const path = `/plants/${encodeURIComponent(plantId)}/spares/recommendations`;
  const first = await api.get<SparesRecommendations>(path, { query: { limit: 1000 } });
  const items = [...first.items];
  let cursor = first.next_cursor;
  for (let i = 0; cursor && i < MAX_PAGES; i++) {
    const page = await api.get<SparesRecommendations>(path, { query: { limit: 1000, cursor } });
    items.push(...page.items);
    cursor = page.next_cursor;
  }
  return { ...first, items, next_cursor: null };
}
