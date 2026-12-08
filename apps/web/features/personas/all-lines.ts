/** Every line the caller can see, with its plant name (bounded: 50 plants). For the home-line and team pickers. */
import { listLines, listPlants } from "@/features/plants/api";

export interface LineOption { id: string; name: string; plant: string }

let cache: { at: number; data: Promise<LineOption[]> } | null = null;

export function loadAllLines(): Promise<LineOption[]> {
  if (cache && Date.now() - cache.at < 60_000) return cache.data;
  const data = (async () => {
    const plants = (await listPlants()).slice(0, 50);
    const per = await Promise.all(plants.map(async (p) => (await listLines(p.id)).map((l) => ({ id: l.id, name: l.name, plant: p.name }))));
    return per.flat();
  })();
  cache = { at: Date.now(), data };
  data.catch(() => { cache = null; });
  return data;
}
