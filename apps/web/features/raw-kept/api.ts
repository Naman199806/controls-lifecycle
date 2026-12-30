/** Which live connections have had old raw values removed (brief 376). Without an API there is nothing removed, unless
 *  a test asks for the sample (`rl.sample.rawRemoved`). */
import { API_CONFIGURED, api } from "@/lib/api";
import type { components } from "@/lib/api/schema";

export type Removed = components["schemas"]["RemovedOut"];

/** The sample: an hour ago, so that every page that can show the note does. Built when asked (no clock at import). */
function sample(): Removed {
  const ago = (ms: number) => new Date(Date.now() - ms).toISOString();
  return { raw_days: 1, items: [{ connection_id: "conn-1", line_id: null, label: "Sample PLC (sample data)",
    removed_before: ago(3_600_000), removed_on: ago(0) }] };
}

export async function removedValues(lineId?: string): Promise<Removed> {
  if (!API_CONFIGURED) {
    const asked = typeof window !== "undefined" && window.localStorage.getItem("rl.sample.rawRemoved");
    return asked ? sample() : { raw_days: 30, items: [] };
  }
  return api.get<Removed>(`/settings/data-retention/removed${lineId ? `?line_id=${encodeURIComponent(lineId)}` : ""}`);
}
