/** Nothing forgotten at shift change (brief 359), pure helpers. The server counts and orders by fixed rules
 *  (rules.carried); this only words it in the person's language. */
import type { Translate } from "../../lib/i18n/locale";
import type { Carried, Carry, CarryItem } from "./types";

const DAY = 86_400_000;
const PARTS = ["night", "morning", "afternoon", "evening"];

export const answerKey = (answer: "lasting" | "temporary" | null | undefined, closed: boolean): string =>
  answer === "temporary" ? (closed ? "carry.temporary_closed" : "carry.temporary_repair") : answer === "lasting" ? "carry.lasting_fix" : "carry.not_said";

function sinceText(c: Carried, t: Translate, locale: string, now: Date): string {
  const date = new Date(`${c.since}T00:00:00Z`);
  const lang = locale === "es" ? "es" : "en-GB";
  const near = now.getTime() - date.getTime() < 7 * DAY;
  const day = near ? date.toLocaleDateString(lang, { weekday: "long", timeZone: "UTC" })
    : date.toLocaleDateString(lang, { day: "numeric", month: "short", timeZone: "UTC" });
  const when = t(near ? "carry.since_weekday" : "carry.since_date", { day });
  const shift = c.since_shift;
  if (!shift) return when;
  return PARTS.includes(shift.toLowerCase()) ? t(`carry.part_${shift.toLowerCase()}`, { day: when }) : t("carry.part_shift", { day: when, name: shift });
}

/** "open for 4 shifts, since Tuesday night". */
export function carriedText(c: Carried, t: Translate, locale = "en", now = new Date()): string {
  if (c.count === 0) return t(c.unit === "days" ? "carry.opened_today" : "carry.new");
  const key = `carry.open_${c.unit}_${c.count === 1 ? "one" : "other"}`;
  return t(key, { n: c.count, since: sinceText(c, t, locale, now) });
}

export const named = (i: Pick<CarryItem, "machine_name" | "text">): string =>
  i.machine_name && !i.text.startsWith(i.machine_name) ? `${i.machine_name}: ${i.text}` : i.text;

export const allItems = (c: Carry): CarryItem[] => {
  const seen = new Map<string, CarryItem>();
  for (const i of [...c.safety.items, ...c.temporary, ...c.open]) if (!seen.has(i.ref)) seen.set(i.ref, i);
  return [...seen.values()];
};

/** What the lead may pick from: the suggestions first, in the rule's order, then the rest. */
export function pickList(c: Carry): { item: CarryItem; why: "safety" | "stops" | "due" | null }[] {
  const by = new Map(allItems(c).map((i) => [i.ref, i]));
  const first = c.suggestions.flatMap((s) => { const item = by.get(s.ref); return item ? [{ item, why: s.why }] : []; });
  const taken = new Set(first.map((x) => x.item.ref));
  return [...first, ...[...by.values()].filter((i) => !taken.has(i.ref)).map((item) => ({ item, why: null }))];
}

export function safetyWords(c: Carry, t: Translate): string {
  const s = c.safety;
  if (!s.answered) return t("carry.safety_unanswered");
  if (s.none) return t("carry.safety_none");
  return s.note || t("carry.safety_events", { n: s.events ?? 0 });
}

/** The same content as headed lists, for the line screen: safety first, never blank. */
export function carrySections(c: Carry, t: Translate, locale = "en", now = new Date()): { heading: string; items: string[] }[] {
  if (!c.recorded) return [];
  const aged = (i: CarryItem) => `${named(i)}, ${carriedText(i.carried, t, locale, now)}`;
  return [
    { heading: t("carry.safety"), items: [safetyWords(c, t), ...c.safety.items.map(named)] },
    { heading: t("carry.first_hour"), items: c.picks.map((p) => `${p.text} (${p.who})`) },
    { heading: t("carry.temporary_title"), items: c.temporary.map(aged) },
    { heading: t("carry.open_title"), items: c.open.map(aged) },
  ].filter((s) => s.items.length > 0);
}
