/** First-week nudges (brief 193): the day-1, day-3 and day-7 messages, computed from the person's own data.
 *  Pure and deterministic. The message says what we see and links to the one place to act. It never judges a part. */
import { WINDOW_DAYS } from "../fix-check/check";
import type { Nudge, NudgeDay, NudgeUser } from "./types";

const DAY = 86_400_000;

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** Whole days from `from` to `to`, never below 0. */
export function daysBetween(from: string | Date, to: string | Date): number {
  return Math.max(0, Math.floor((new Date(to).getTime() - new Date(from).getTime()) / DAY));
}

/** The moment a preview is computed for: sign-up plus the day number. */
export function asOf(user: NudgeUser, day: NudgeDay): Date {
  return new Date(Date.parse(user.signupAt) + day * DAY);
}

/** Days left before a fix has a full result window; 0 once it is ready. */
const daysLeft = (doneAt: string, now: Date) => Math.max(0, WINDOW_DAYS - daysBetween(doneAt, now));

export function nudgeFor(user: NudgeUser, day: NudgeDay): Nudge {
  const now = asOf(user, day);
  const done = user.fixes.filter((f) => Date.parse(f.doneAt) <= now.getTime());
  const early = done.filter((f) => daysLeft(f.doneAt, now) > 0);
  const ready = done.filter((f) => daysLeft(f.doneAt, now) === 0);

  if (day === 1) {
    if (!user.stopLogAt || Date.parse(user.stopLogAt) > now.getTime()) {
      return { day, title: "Add your stop log", body: "Add one line's stop log. It takes about 5 minutes and shows your biggest losses.", href: "/try/mine", cta: "Add a stop log" };
    }
    const age = daysBetween(user.stopLogAt, now);
    return { day, title: `Your stop log is ${plural(age, "day")} old`, body: "Add the stops since then so your losses stay current.", href: "/import", cta: "Add recent stops" };
  }

  if (day === 3) {
    if (early.length) {
      const soonest = Math.min(...early.map((f) => daysLeft(f.doneAt, now)));
      return { day, title: `${plural(early.length, "fix", "fixes")} ${early.length === 1 ? "is" : "are"} too early to judge`,
        body: `A fix needs ${plural(WINDOW_DAYS, "day")} of stops to compare. The first one is ready in ${plural(soonest, "day")}.`, href: "/work-orders", cta: "See your fixes" };
    }
    if (!done.length) {
      return { day, title: "No fix logged yet", body: "Pick your biggest loss and log the fix. We compare the stops before and after.", href: "/work-orders", cta: "Log a fix" };
    }
    return { day, title: "Your fixes are ready to check", body: "Every fix you logged has enough days of stops to compare.", href: "/reports", cta: "See results" };
  }

  if (ready.length) {
    const lines = [...new Set(ready.map((f) => f.line))].sort();
    return { day, title: `Results are ready for ${lines.join(", ")}`, body: `${plural(ready.length, "fix", "fixes")} can be judged now: stops before the fix against stops after it.`, href: "/reports", cta: "See results" };
  }
  if (early.length) {
    const soonest = Math.min(...early.map((f) => daysLeft(f.doneAt, now)));
    return { day, title: "No results yet", body: `The first fix is ready to judge in ${plural(soonest, "day")}.`, href: "/work-orders", cta: "See your fixes" };
  }
  return { day, title: "No results yet", body: "Log a fix and we start counting stops before and after it.", href: "/work-orders", cta: "Log a fix" };
}

export const nudgesFor = (user: NudgeUser, days: NudgeDay[] = [1, 3, 7]): Nudge[] => days.map((d) => nudgeFor(user, d));
