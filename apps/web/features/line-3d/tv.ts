/** Pure: what the floor TV looks at (brief 342). It turns between the chosen views and jumps to a new stop. */
export const DWELL_MS = 20_000;
export const JUMP_MS = 30_000;

export interface TvState {
  /** The chosen view on screen. */
  index: number;
  since: number;
  /** The newly stopped machine on screen instead, or null. */
  jump: string | null;
  /** The machines stopped at the last look; null before the first. */
  known: ReadonlyArray<string> | null;
}

export const tvStart = (now: number): TvState => ({ index: 0, since: now, jump: null, known: null });

export function tvStep(state: TvState, now: number, { views, stopped }: { views: number; stopped: ReadonlyArray<string> }): TvState {
  const fresh = state.known ? stopped.filter((id) => !state.known!.includes(id)) : [];
  const next: TvState = { ...state, known: stopped, index: views ? state.index % views : 0 };
  if (fresh.length) return { ...next, jump: fresh[fresh.length - 1], since: now };
  if (next.jump) return stopped.includes(next.jump) && now - next.since < JUMP_MS ? next : { ...next, jump: null, since: now };
  return views > 1 && now - next.since >= DWELL_MS ? { ...next, index: (next.index + 1) % views, since: now } : next;
}
