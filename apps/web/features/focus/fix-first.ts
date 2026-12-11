/**
 * "What to fix first" (brief 167): ONE function, used by Home (the cockpit's losses) and the line Overview (its
 * Biggest loss card), over the same list of faults and the same window, so the two pages cannot name different
 * answers. Rule: the fault (same machine, same fault) that cost the most downtime minutes in the window; ties by
 * more stops, then by name. Pure and deterministic; no AI. Read-only.
 */
export interface LossCandidate {
  key: string;
  machine_id: string | null;
  machine: string;
  fault: string;
  stops: number;
  minutes: number;
  last_stop: string;
}

export function rankFixFirst<T extends LossCandidate>(losses: readonly T[]): T[] {
  return [...losses].sort((a, b) => b.minutes - a.minutes || b.stops - a.stops || a.key.localeCompare(b.key));
}

export const FIX_FIRST_RULE =
  "Faults on this line in the window shown, grouped as the same fault on the same machine, ranked by downtime minutes, then by number of stops.";
