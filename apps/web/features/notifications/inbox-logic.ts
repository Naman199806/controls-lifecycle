/**
 * One inbox (brief 182): alerts, notifications, review items waiting for me and changes on my line, as one list.
 * Pure rules, unit-tested in inbox-logic.test.ts. Nothing here decides whether a part is safe to install:
 * an item only says what happened and where to open the record.
 */
import type { Role } from "../roles/logic";

export type InboxType = "alert" | "notification" | "review" | "change";
/** What the item is about; roles pick the topics they lead with. */
export type InboxTopic = "stop" | "fault" | "part" | "work" | "summary" | "change";

export type Severity = "safety" | "critical" | "normal";

export interface InboxItem {
  id: string;
  type: InboxType;
  topic: InboxTopic;
  /** What happened, in one line. */
  text: string;
  lineId: string | null;
  lineName: string | null;
  machine: string | null;
  at: string;
  /** How urgent it is. Only "safety" and "critical" break through quiet hours and off-shift. Default "normal". */
  severity?: Severity;
  /** FYI items are listed but never counted on the bell: they do not need anything from me. */
  fyi?: boolean;
  /** The one button: opens the record. */
  action: { label: string; href: string };
}

export const TYPE_LABEL: Record<InboxType, string> = {
  alert: "Alerts", notification: "Notifications", review: "Review", change: "Changes",
};
export const TYPES: InboxType[] = ["alert", "notification", "review", "change"];

// ---- done (kept 30 days) --------------------------------------------------------------------------------------

export const DONE_DAYS = 30;
export type DoneMap = Record<string, { item: InboxItem; doneAt: string }>;

export function pruneDone(map: DoneMap, now: Date): DoneMap {
  const cutoff = now.getTime() - DONE_DAYS * 86_400_000;
  return Object.fromEntries(Object.entries(map).filter(([, v]) => new Date(v.doneAt).getTime() >= cutoff));
}

/** Mark these ids done. `known` supplies the item copy kept for the Done list. */
export function markDone(map: DoneMap, ids: string[], now: Date, known: InboxItem[] = []): DoneMap {
  const byId = new Map(known.map((i) => [i.id, i]));
  const out = { ...map };
  for (const id of ids) {
    const item = byId.get(id) ?? map[id]?.item;
    if (item) out[id] = { item, doneAt: now.toISOString() };
  }
  return out;
}

// ---- snooze --------------------------------------------------------------------------------------------------

export type SnoozeMap = Record<string, { item: InboxItem; until: string }>;
export type SnoozeChoice = "1h" | "end-of-shift" | "tomorrow";
export const SNOOZE_LABEL: Record<SnoozeChoice, string> = { "1h": "1 hour", "end-of-shift": "End of shift", tomorrow: "Tomorrow" };

/** A snooze that has not ended yet. */
export const isSnoozed = (map: SnoozeMap, id: string, now: Date) => !!map[id] && new Date(map[id].until).getTime() > now.getTime();

/** Drop snoozes that have ended: the item is back in the inbox. */
export function pruneSnoozed(map: SnoozeMap, now: Date): SnoozeMap {
  return Object.fromEntries(Object.entries(map).filter(([, v]) => new Date(v.until).getTime() > now.getTime()));
}

export const MAX_SNOOZE_DAYS = 30;

/** Items that are neither done nor snoozed. */
export const openItems = (items: InboxItem[], done: DoneMap, snoozed: SnoozeMap = {}, now: Date = new Date(0)) =>
  items.filter((i) => !done[i.id] && !isSnoozed(snoozed, i.id, now));

export function snoozedItems(map: SnoozeMap, now: Date): InboxItem[] {
  return Object.values(pruneSnoozed(map, now)).sort((a, b) => (a.until < b.until ? -1 : 1)).map((v) => v.item);
}

/** Put these ids to sleep until `until`. `known` supplies the item copy kept for the Snoozed list. */
export function snoozeItems(map: SnoozeMap, ids: string[], until: Date, known: InboxItem[] = []): SnoozeMap {
  const byId = new Map(known.map((i) => [i.id, i]));
  const out = { ...map };
  for (const id of ids) {
    const item = byId.get(id) ?? map[id]?.item;
    if (item) out[id] = { item, until: until.toISOString() };
  }
  return out;
}

/**
 * When a snooze choice ends. "End of shift" is the end of the shift I am in (or the next one's end when off shift); with
 * no shift known it is 17:00 local. "Tomorrow" is 08:00 local, or the start of my first shift when known.
 */
export function snoozeUntil(choice: SnoozeChoice, now: Date, shifts: Shift[] | null = null, tz: string | null = null): Date {
  if (choice === "1h") return new Date(now.getTime() + 3_600_000);
  if (choice === "end-of-shift") {
    const cur = shifts?.length ? shiftAt(now, shifts, tz) : null;
    if (cur) return new Date(now.getTime() + ((minutes(cur.end) - wallMinutes(now, tz) + 1440) % 1440 || 1440) * 60_000);
    if (shifts?.length) {
      const t = wallMinutes(now, tz);
      const next = shifts.map((x) => (minutes(x.end) - t + 1440) % 1440 || 1440).sort((a, b) => a - b)[0];
      return new Date(now.getTime() + next * 60_000);
    }
    const d = new Date(now); d.setHours(17, 0, 0, 0);
    if (d.getTime() <= now.getTime()) d.setDate(d.getDate() + 1);
    return d;
  }
  if (shifts?.length) {
    const first = Math.min(...shifts.map((x) => minutes(x.start)));
    return new Date(now.getTime() + (1440 - wallMinutes(now, tz) + first) * 60_000);
  }
  const d = new Date(now); d.setDate(d.getDate() + 1); d.setHours(8, 0, 0, 0);
  return d;
}

/** A picked time must be in the future and within 30 days; returns an error to show, or null. */
export function snoozePickError(until: Date | null, now: Date): string | null {
  if (!until || Number.isNaN(until.getTime())) return "Pick a date and time.";
  if (until.getTime() <= now.getTime()) return "Pick a time in the future.";
  if (until.getTime() > now.getTime() + MAX_SNOOZE_DAYS * 86_400_000) return `Pick a time within ${MAX_SNOOZE_DAYS} days.`;
  return null;
}

export function doneItems(done: DoneMap, now: Date): InboxItem[] {
  return Object.values(pruneDone(done, now)).sort((a, b) => (a.doneAt < b.doneAt ? 1 : -1)).map((v) => v.item);
}

// ---- grouping and filters -------------------------------------------------------------------------------------

const byNewest = (a: InboxItem, b: InboxItem) => (a.at < b.at ? 1 : a.at > b.at ? -1 : 0);
const sameDay = (a: Date, b: Date) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();

export function groupByDay(items: InboxItem[], now: Date): { today: InboxItem[]; earlier: InboxItem[] } {
  const sorted = [...items].sort(byNewest);
  return {
    today: sorted.filter((i) => sameDay(new Date(i.at), now)),
    earlier: sorted.filter((i) => !sameDay(new Date(i.at), now)),
  };
}

export interface RoleView { topics: InboxTopic[] | null; lineId: string | null }

/** The view each role opens on. Manager: line-level summaries. Maintenance: stops, faults, parts. Line owner: my line. */
export function roleView(role: Role | null, homeLineId: string | null): RoleView {
  if (role === "manager") return { topics: ["summary", "change"], lineId: null };
  if (role === "maintenance") return { topics: ["stop", "fault", "part", "work"], lineId: null };
  if (role === "line-owner") return { topics: null, lineId: homeLineId };
  return { topics: null, lineId: null };
}

export interface InboxFilter { line?: string | "all"; type?: InboxType | "all" }

/** Role view first, then the person's own filters. An explicit line choice replaces the role's line. Items with no line (plant-wide) stay in a line view. */
export function visibleItems(items: InboxItem[], view: RoleView, f: InboxFilter): InboxItem[] {
  const line = f.line && f.line !== "all" ? f.line : null;
  const roleLine = f.line === "all" ? null : view.lineId;
  return items.filter((i) => {
    if (view.topics && !view.topics.includes(i.topic)) return false;
    if (line) { if (i.lineId !== line) return false; }
    else if (roleLine && i.lineId && i.lineId !== roleLine) return false;
    if (f.type && f.type !== "all" && i.type !== f.type) return false;
    return true;
  }).sort(byNewest);
}

/** Lines present in the items, for the line filter. */
export function lineOptions(items: InboxItem[]): { id: string; name: string }[] {
  const m = new Map<string, string>();
  for (const i of items) if (i.lineId) m.set(i.lineId, i.lineName ?? i.lineId);
  return [...m].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name));
}

export const badgeCount = (n: number) => (n > 99 ? "99+" : String(n));

// ---- quiet hours and off-shift ----------------------------------------------------------------------------------

const minutes = (hm: string) => { const [h, m] = hm.split(":").map(Number); return h * 60 + m; };

/** One shift of my line's calendar, local wall time HH:MM (end before start = it ends the next day). */
export interface Shift { name?: string; start: string; end: string }
export interface ShiftCalendar { tz: string; shifts: Shift[] }

/** Minutes since midnight on the wall clock in `tz` (the browser's zone when null or unknown). */
export function wallMinutes(now: Date, tz: string | null): number {
  if (tz) {
    try {
      const p = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(now);
      return Number(p.find((x) => x.type === "hour")!.value) * 60 + Number(p.find((x) => x.type === "minute")!.value);
    } catch { /* unknown zone: use the browser's */ }
  }
  return now.getHours() * 60 + now.getMinutes();
}

const inWindow = (t: number, start: string, end: string) => {
  const s = minutes(start), e = minutes(end);
  if (s === e) return false;
  return s < e ? t >= s && t < e : t >= s || t < e;
};

/** True when `now` (local time) is inside quiet hours; the window may cross midnight. */
export function inQuietHours(now: Date, q: { start: string; end: string; tz?: string | null } | null): boolean {
  if (!q) return false;
  return inWindow(wallMinutes(now, q.tz ?? null), q.start, q.end);
}

/** The shift I am in right now, or null (off shift). */
export function shiftAt(now: Date, shifts: Shift[], tz: string | null): Shift | null {
  const t = wallMinutes(now, tz);
  return shifts.find((x) => inWindow(t, x.start, x.end)) ?? null;
}

export interface QuietContext {
  now: Date;
  /** My quiet hours, in my own time zone (browser time when tz is absent). */
  quiet: { start: string; end: string; tz?: string | null } | null;
  /** My home line's shifts; null when unknown (then off-shift never applies). */
  calendar: ShiftCalendar | null;
}

export type QuietReason = "quiet-hours" | "off-shift";
export const quietReason = (c: QuietContext): QuietReason | null =>
  inQuietHours(c.now, c.quiet) ? "quiet-hours"
    : c.calendar && c.calendar.shifts.length > 0 && !shiftAt(c.now, c.calendar.shifts, c.calendar.tz) ? "off-shift" : null;

export interface Delivered {
  /** Shown and counted on the bell now. */
  held: boolean;
  /** Safety or critical during quiet hours / off shift: it gets through, and says why. */
  breaksThrough: boolean;
  /** Plain words for the person: why it was held, or why it still reached them. */
  why: string | null;
}

/**
 * Quiet hours and off-shift follow my shift. During them only safety and critical-severity items break through, and they
 * say why; everything else is held (still listed, not counted). Outside them nothing is held.
 */
export function deliveryOf(item: InboxItem, c: QuietContext): Delivered {
  const reason = quietReason(c);
  if (!reason) return { held: false, breaksThrough: false, why: null };
  const when = reason === "quiet-hours" ? "your quiet hours" : "you are off shift";
  if (item.severity === "safety") return { held: false, breaksThrough: true, why: `Safety item: shown even though ${when} apply.` };
  if (item.severity === "critical") return { held: false, breaksThrough: true, why: `Critical item: shown even though ${when} apply.` };
  return { held: true, breaksThrough: false, why: reason === "quiet-hours" ? "Held during your quiet hours." : "Held while you are off shift." };
}

/** What the bell counts: items that need me (not FYI), not held by quiet hours or off-shift. */
export function bellItems(items: InboxItem[], c: QuietContext, opts: { digest?: boolean } = {}): InboxItem[] {
  return items.filter((i) => {
    if (i.fyi) return false;
    const d = deliveryOf(i, c);
    if (d.held) return false;
    // In digest mode only what breaks through is worth a number; the rest arrives once, in the digest.
    return !opts.digest || i.severity === "safety" || i.severity === "critical";
  });
}

// ---- repeats and lines -------------------------------------------------------------------------------------------

export interface InboxGroup {
  key: string;
  /** Newest first. */
  items: InboxItem[];
  count: number;
  /** The oldest item's time. */
  since: string;
  latest: InboxItem;
}

/** The same thing happening again reads the same once times and ids are taken out ("Line 3 jam at 7:10" = "... at 7:42"). */
export const repeatKey = (i: InboxItem) =>
  [i.type, i.lineId ?? "", i.machine ?? "", i.text.toLowerCase().replace(/(\s+(at|since|from))?\s*\b\d{1,2}:\d{2}(\s?[ap]m)?\b/g, "").replace(/#\d+/g, "").replace(/\s+/g, " ").trim()].join("|");

/** Fold repeats into one group each ("Line 3 jam x6 since 7:10"); a single item is a group of one. Newest group first. */
export function groupRepeats(items: InboxItem[]): InboxGroup[] {
  const by = new Map<string, InboxItem[]>();
  for (const i of items) by.set(repeatKey(i), [...(by.get(repeatKey(i)) ?? []), i]);
  return [...by].map(([key, list]) => {
    const sorted = [...list].sort(byNewest);
    return { key, items: sorted, count: sorted.length, since: sorted[sorted.length - 1].at, latest: sorted[0] };
  }).sort((a, b) => byNewest(a.latest, b.latest));
}

export const WHOLE_PLANT_LABEL = "Whole plant";

/** Sections per line (A to Z, whole plant last), each holding its groups. */
export function groupByLine(groups: InboxGroup[]): { line: string; lineId: string | null; groups: InboxGroup[] }[] {
  const by = new Map<string, { line: string; lineId: string | null; groups: InboxGroup[] }>();
  for (const g of groups) {
    const line = g.latest.lineName ?? WHOLE_PLANT_LABEL;
    const cur = by.get(line) ?? { line, lineId: g.latest.lineId, groups: [] };
    cur.groups.push(g);
    by.set(line, cur);
  }
  return [...by.values()].sort((a, b) => (a.line === WHOLE_PLANT_LABEL ? 1 : b.line === WHOLE_PLANT_LABEL ? -1 : a.line.localeCompare(b.line)));
}

// ---- daily digest preview (what an email would say; nothing is sent) ------------------------------------------

export interface Digest {
  subject: string;
  intro: string;
  sections: { heading: string; lines: { text: string; where: string | null; href: string }[] }[];
  footer: string;
}

const WHOLE_PLANT = "Whole plant";

export function buildDigest(items: InboxItem[], now: Date): Digest {
  const footer = "This is a preview. Nothing is sent: Racklore does not send email from this page.";
  if (items.length === 0) return { subject: "Nothing needs attention", intro: "No open items on your lines today.", sections: [], footer };
  const groups = new Map<string, InboxItem[]>();
  for (const i of [...items].sort(byNewest)) {
    const k = i.lineName ?? WHOLE_PLANT;
    groups.set(k, [...(groups.get(k) ?? []), i]);
  }
  const heads = [...groups.keys()].sort((a, b) => (a === WHOLE_PLANT ? 1 : b === WHOLE_PLANT ? -1 : a.localeCompare(b)));
  const day = now.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
  return {
    subject: `${items.length} ${items.length === 1 ? "thing needs" : "things need"} attention`,
    intro: `Your daily digest for ${day}.`,
    sections: heads.map((h) => ({
      heading: h,
      lines: groups.get(h)!.map((i) => ({ text: i.text, where: i.machine, href: i.action.href })),
    })),
    footer,
  };
}
