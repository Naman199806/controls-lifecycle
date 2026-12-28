/** What is said about a clock that is wrong (brief 366), for data health, the connect page, the machine's card and the
 *  line map. The verdict comes from the server's fixed rule; this only puts it into words. Racklore never sets a clock. */
import type { Translate } from "@/lib/i18n/locale";
import type { Clock } from "./types";

/** The same limit as the server's rule (rules.source_clock.LIMIT_S). */
export const LIMIT_S = 120;

export const isWrong = (c: Clock) => c.verdict === "behind" || c.verdict === "ahead" || c.verdict === "jumping";

/** "40 s", "7 minutes", "1 hour 5 minutes". */
export function amount(seconds: number, t: Translate): string {
  const s = Math.abs(seconds);
  if (s < 90) return t("clock.seconds", { n: Math.round(s) });
  const total = Math.round(s / 60);
  const h = Math.floor(total / 60), m = total % 60;
  const minutes = m === 1 ? t("clock.minute") : t("clock.minutes", { n: m });
  if (!h) return minutes;
  const hours = h === 1 ? t("clock.hour") : t("clock.hours", { n: h });
  return m ? `${hours} ${minutes}` : hours;
}

/** The accepted correction is as far off as a wrong clock: the clock changed, or was set right. */
export const outgrown = (c: Clock) =>
  !!c.correction && !c.correction.until_ts && c.residual_s != null && Math.abs(c.residual_s) >= LIMIT_S;

/** The correction as a sentence, with what it leaves alone. Null when there is none. */
export function correctedText(c: Clock, t: Translate, date: (iso: string) => string): string | null {
  const fix = c.correction;
  if (!fix) return null;
  const vars = { amount: amount(fix.seconds, t), from: date(fix.from_ts), until: fix.until_ts ? date(fix.until_ts) : "" };
  const key = `clock.corrected_${fix.seconds > 0 ? "later" : "earlier"}${fix.until_ts ? "_until" : ""}`;
  return `${t(key, vars)} ${t("clock.kept")}`;
}

const verdictKey = (c: Clock) =>
  c.verdict === "jumping" ? `clock.jumping_${(c.offset_s ?? 0) > 0 ? "behind" : "ahead"}` : `clock.${c.verdict}`;

/** What is wrong and what to do at the plant. Empty when the clock is not known to be wrong. */
export function wrongText(c: Clock, t: Translate): string[] {
  if (!isWrong(c) || c.offset_s == null) return [];
  const out = [t(verdictKey(c), { source: c.label, amount: amount(c.offset_s, t) })];
  if (c.hint === "zone_or_dst") out.push(t("clock.zone"));
  out.push(t("clock.fix"));
  return out;
}

/** The sentences of one source's warning; empty when there is nothing to warn about. */
export function warning(c: Clock, t: Translate, date: (iso: string) => string): string[] {
  const out = wrongText(c, t);
  const fixed = correctedText(c, t, date);
  if (fixed) out.push(out.length ? fixed : `${c.label}: ${fixed}`);
  if (outgrown(c)) out.push(t("clock.outgrown", { source: c.label, amount: amount(c.residual_s!, t) }));
  return out;
}

/** The one line on the connect page when nothing is wrong: the clock is right, or cannot be told. */
export function statusText(c: Clock, t: Translate): string {
  if (c.verdict === "cannot_tell") return `${t("clock.cannot", { source: c.label })} ${t(`clock.why_${c.reason ?? "not_heard"}`)}`;
  return t(verdictKey(c), { source: c.label, amount: amount(c.offset_s ?? 0, t) });
}

/** The collector PC's own clock, in the words `collector doctor` uses (brief 366): `offset` is our clock minus the
 *  PC's, so positive means the PC is behind. */
export const PC_CLOCK_LIMIT_S = 2;
export function pcClock(offset: number | null, t: Translate): string {
  if (offset === null) return t("clock.pc_unknown");
  if (Math.abs(offset) <= PC_CLOCK_LIMIT_S) return t("clock.pc_ok", { n: PC_CLOCK_LIMIT_S });
  return t(offset > 0 ? "clock.pc_behind" : "clock.pc_ahead", { amount: amount(offset, t) });
}

/** Per machine, how far its numbers' times are off: what is measured, less any correction. Machines whose clock is
 *  right or cannot be told are left out. */
export function machineOffsets(clocks: ReadonlyArray<Clock>): Map<string, number> {
  const out = new Map<string, number>();
  for (const c of clocks) {
    const off = isWrong(c) || outgrown(c) ? c.residual_s : null;
    if (off == null || Math.abs(off) < LIMIT_S) continue;
    for (const m of c.machines) out.set(m.id, off);
  }
  return out;
}
