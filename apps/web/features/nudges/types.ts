/** First-week nudges (brief 193). Preview only: nothing here sends a message. Synthetic data, no names or emails. */
export type NudgeDay = 1 | 3 | 7;
export const NUDGE_DAYS: NudgeDay[] = [1, 3, 7];

export interface NudgeFix { machine: string; line: string; doneAt: string }

/** What we know about one new user. Dates are ISO strings. */
export interface NudgeUser {
  id: string;
  /** Who this preview is for, in words: "Maintenance lead, Filler line 1". Never a name. */
  label: string;
  signupAt: string;
  /** When the stop log was last added; null when none yet. */
  stopLogAt: string | null;
  fixes: NudgeFix[];
}

export interface Nudge {
  day: NudgeDay;
  title: string;
  body: string;
  /** The one link, and the words on it (a verb). */
  href: string;
  cta: string;
}
