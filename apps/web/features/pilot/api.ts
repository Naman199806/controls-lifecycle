/** Pilot proof client (brief 278). The scorecard and sign-off rules run in `./logic` (the mirror of `rules.pilot_scorecard`)
 *  until the API serves them; today the page always shows the labelled sample, and sign-off is kept in this browser only. */
import { computeScorecard, emptySignOff, record, verifyAudit } from "./logic";
import { SAMPLE_INPUT } from "./mock";
import type { Decision, Scorecard, SignOff } from "./types";

const KEY = "cl.pilot-proof.signoff.v1";
const pause = () => new Promise((r) => setTimeout(r, 120));

export async function getScorecard(): Promise<Scorecard> {
  await pause();
  return computeScorecard(SAMPLE_INPUT);
}

export function loadSignOff(): SignOff {
  try {
    const raw = typeof window === "undefined" ? null : window.localStorage.getItem(KEY);
    const s = raw ? (JSON.parse(raw) as SignOff) : emptySignOff();
    return verifyAudit(s.audit) ? s : emptySignOff();   // a trail that does not verify is not trusted
  } catch { return emptySignOff(); }
}

export function saveSignOff(s: SignOff): void {
  try { window.localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* storage full or blocked: the page still works for this visit */ }
}

export function decide(card: Scorecard["lines"][number], action: Decision, o: { by: string; role: string; comment?: string; seenDigest?: string }): SignOff {
  const next = record(loadSignOff(), card, action, { ...o, at: new Date().toISOString() });
  saveSignOff(next);
  return next;
}

export function resetSample(): void {
  try { window.localStorage.removeItem(KEY); } catch { /* nothing to clear */ }
}
