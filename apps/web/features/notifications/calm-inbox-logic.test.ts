import assert from "node:assert/strict";
import { test } from "node:test";
import {
  bellItems, deliveryOf, groupByLine, groupRepeats, openItems, quietReason, shiftAt, snoozeItems, snoozePickError, snoozeUntil,
  snoozedItems, wallMinutes, type InboxItem, type QuietContext, type ShiftCalendar,
} from "./inbox-logic";
import { alertItem, deliveryItem, severityOf } from "./inbox-sources";

// Brief 258: one calm inbox. Grouping of repeats, quiet hours and off-shift, snooze, and what the bell counts.

const at = (hhmm: string, day = "2026-12-12") => `${day}T${hhmm}:00.000Z`;
const T = (hhmm: string) => new Date(at(hhmm));

const it = (id: string, over: Partial<InboxItem> = {}): InboxItem => ({
  id, type: "alert", topic: "stop", text: "Line 3 jam", lineId: "l3", lineName: "Line 3", machine: "Filler 2",
  at: at("07:10"), action: { label: "Open machine", href: "/machines/m1" }, ...over,
});

const CAL: ShiftCalendar = { tz: "UTC", shifts: [{ name: "Early", start: "06:00", end: "14:00" }, { name: "Late", start: "14:00", end: "22:00" }] };
const ctx = (hhmm: string, over: Partial<QuietContext> = {}): QuietContext => ({ now: T(hhmm), quiet: null, calendar: CAL, ...over });

// ---- grouping ---------------------------------------------------------------------------------------------------

test("the same thing again folds into one group with a count and the first time", () => {
  const g = groupRepeats([
    it("a", { at: at("07:10") }), it("b", { at: at("07:42") }), it("c", { at: at("08:05") }),
    it("d", { text: "Line 3 jam at 9:15", at: at("09:15") }),                         // a time in the text is not a different jam
    it("e", { text: "Cap feeder starved", at: at("08:30") }),
  ]);
  assert.equal(g.length, 2);
  const jam = g.find((x) => x.latest.text.startsWith("Line 3 jam"))!;
  assert.equal(jam.count, 4);
  assert.equal(jam.since, at("07:10"));
  assert.equal(jam.latest.id, "d");
  assert.deepEqual(jam.items.map((i) => i.id), ["d", "c", "b", "a"]);
});

test("different line, machine or type never fold together", () => {
  const g = groupRepeats([
    it("a"), it("b", { lineId: "l4", lineName: "Line 4" }), it("c", { machine: "Packer 1" }), it("d", { type: "notification" }),
  ]);
  assert.equal(g.length, 4);
  assert.ok(g.every((x) => x.count === 1));
});

test("groups are newest first and a single item is a group of one", () => {
  const g = groupRepeats([it("a", { text: "Old", at: at("06:00") }), it("b", { text: "New", at: at("09:00") })]);
  assert.deepEqual(g.map((x) => x.latest.id), ["b", "a"]);
  assert.equal(g[0].count, 1);
});

test("group by line: A to Z, whole plant last, repeats stay folded inside their line", () => {
  const items = [
    it("a", { lineId: "l4", lineName: "Line 4", text: "X" }), it("b"), it("c", { at: at("08:00") }),
    it("d", { lineId: null, lineName: null, machine: null, text: "Review" }),
  ];
  const by = groupByLine(groupRepeats(items));
  assert.deepEqual(by.map((s) => s.line), ["Line 3", "Line 4", "Whole plant"]);
  assert.equal(by[0].groups.length, 1);
  assert.equal(by[0].groups[0].count, 2);
});

// ---- quiet hours and off-shift ------------------------------------------------------------------------------------

test("wall time follows the line's time zone, not the browser's", () => {
  assert.equal(wallMinutes(T("12:30"), "UTC"), 750);
  assert.equal(wallMinutes(T("12:30"), "Asia/Kolkata"), 18 * 60);                       // UTC+5:30
});

test("shifts: inside one, outside all (a shift may cross midnight)", () => {
  assert.equal(shiftAt(T("07:00"), CAL.shifts, "UTC")?.name, "Early");
  assert.equal(shiftAt(T("14:00"), CAL.shifts, "UTC")?.name, "Late");
  assert.equal(shiftAt(T("23:00"), CAL.shifts, "UTC"), null);
  const night = [{ start: "22:00", end: "06:00", tz: "UTC" }];
  assert.ok(shiftAt(T("01:00"), night, "UTC"));
  assert.equal(shiftAt(T("12:00"), night, "UTC"), null);
});

test("quiet reason: quiet hours first, then off-shift; on shift with no quiet hours is calm", () => {
  assert.equal(quietReason(ctx("09:00")), null);
  assert.equal(quietReason(ctx("23:00")), "off-shift");
  assert.equal(quietReason(ctx("09:00", { quiet: { start: "08:00", end: "10:00", tz: "UTC" } })), "quiet-hours");
  assert.equal(quietReason(ctx("23:00", { quiet: { start: "22:00", end: "06:00", tz: "UTC" } })), "quiet-hours");
  assert.equal(quietReason(ctx("23:00", { calendar: null })), null);                       // shift unknown: never off-shift
});

test("when quiet, only safety and critical break through, and they say why", () => {
  const c = ctx("23:00");
  const normal = deliveryOf(it("n"), c);
  assert.deepEqual([normal.held, normal.breaksThrough], [true, false]);
  assert.match(normal.why!, /off shift/);
  const crit = deliveryOf(it("c", { severity: "critical" }), c);
  assert.deepEqual([crit.held, crit.breaksThrough], [false, true]);
  assert.match(crit.why!, /Critical/);
  const safety = deliveryOf(it("s", { severity: "safety" }), ctx("09:00", { quiet: { start: "08:00", end: "10:00", tz: "UTC" } }));
  assert.equal(safety.breaksThrough, true);
  assert.match(safety.why!, /Safety item.*quiet hours/);
});

test("outside quiet hours nothing is held and nothing needs an excuse", () => {
  const d = deliveryOf(it("n", { severity: "critical" }), ctx("09:00"));
  assert.deepEqual(d, { held: false, breaksThrough: false, why: null });
});

// ---- the bell ----------------------------------------------------------------------------------------------------

test("the bell counts what needs me, never FYI", () => {
  const items = [it("a"), it("b", { fyi: true }), it("c", { type: "review", text: "Review it" })];
  assert.deepEqual(bellItems(items, ctx("09:00")).map((i) => i.id), ["a", "c"]);
});

test("the bell does not count held items, but does count safety and critical", () => {
  const items = [it("a"), it("b", { severity: "critical", text: "Spare gone" }), it("c", { severity: "safety", text: "Guard open" }), it("d", { fyi: true, severity: "safety", text: "FYI" })];
  assert.deepEqual(bellItems(items, ctx("23:00")).map((i) => i.id), ["b", "c"]);
});

test("in digest mode the bell counts only what breaks through", () => {
  const items = [it("a"), it("b", { severity: "critical", text: "Spare gone" })];
  assert.deepEqual(bellItems(items, ctx("09:00"), { digest: true }).map((i) => i.id), ["b"]);
});

// ---- snooze ------------------------------------------------------------------------------------------------------

test("snoozed items leave the inbox until their time, then come back by themselves", () => {
  const items = [it("a"), it("b", { text: "Other" })];
  const map = snoozeItems({}, ["a"], T("10:00"), items);
  assert.deepEqual(openItems(items, {}, map, T("09:00")).map((i) => i.id), ["b"]);
  assert.deepEqual(openItems(items, {}, map, T("10:00")).map((i) => i.id), ["a", "b"]);   // the minute it ends it is back
  assert.deepEqual(snoozedItems(map, T("09:00")).map((i) => i.id), ["a"]);
  assert.deepEqual(snoozedItems(map, T("11:00")), []);
});

test("snooze for 1 hour, end of shift and tomorrow", () => {
  assert.equal(snoozeUntil("1h", T("09:30")).toISOString(), at("10:30"));
  assert.equal(snoozeUntil("end-of-shift", T("09:30"), CAL.shifts, "UTC").toISOString(), at("14:00"));
  assert.equal(snoozeUntil("end-of-shift", T("23:00"), CAL.shifts, "UTC").toISOString(), "2026-12-13T14:00:00.000Z");   // off shift: the next shift to end
  assert.equal(snoozeUntil("tomorrow", T("09:30"), CAL.shifts, "UTC").toISOString(), "2026-12-13T06:00:00.000Z");              // first shift starts 06:00
});

test("end of shift with no shift known is 17:00 local, tomorrow is 08:00", () => {
  const now = new Date(2026, 11, 12, 9, 0);
  const eos = snoozeUntil("end-of-shift", now);
  assert.deepEqual([eos.getDate(), eos.getHours(), eos.getMinutes()], [12, 17, 0]);
  const late = snoozeUntil("end-of-shift", new Date(2026, 11, 12, 18, 0));
  assert.equal(late.getDate(), 13);
  const tm = snoozeUntil("tomorrow", now);
  assert.deepEqual([tm.getDate(), tm.getHours()], [13, 8]);
});

test("a picked time must be in the future and within 30 days", () => {
  const now = T("09:00");
  assert.match(snoozePickError(null, now)!, /Pick a date/);
  assert.match(snoozePickError(T("08:00"), now)!, /future/);
  assert.match(snoozePickError(new Date(now.getTime() + 31 * 86_400_000), now)!, /30 days/);
  assert.equal(snoozePickError(T("10:00"), now), null);
});

// ---- where severity and FYI come from ------------------------------------------------------------------------------

const alert = (over: object) => ({
  id: "1", kind: "lifecycle_change", title: "1756-L61/B is now Discontinued", body: "", old_value: null, new_value: "x", catalog_number: null,
  device_id: null, machine_id: "m1", storeroom_id: null, source_url: null, source_note: null, created_at: at("08:00"), read: false, ...over,
}) as Parameters<typeof alertItem>[0];

test("severity is a fixed rule on the item: safety words, or no spare left", () => {
  assert.equal(severityOf("Guard open on Packer 1"), "safety");
  assert.equal(severityOf("E-stop circuit bulletin"), "safety");
  assert.equal(severityOf("Light curtain fault"), "safety");
  assert.equal(severityOf("Line 3 jam"), "normal");
  assert.equal(alertItem(alert({ kind: "spare_zero", title: "No 1756-L61/B left" })).severity, "critical");
  assert.equal(alertItem(alert({ title: "Lockout procedure changed" })).severity, "safety");
  assert.equal(alertItem(alert({})).severity, "normal");
});

test("reports are FYI, alerts and my work need me", () => {
  const d = (kind: string, subject = "x") => deliveryItem({ id: "1", kind, subject, link: null, sent_at: at("07:00"), created_at: at("07:00") } as Parameters<typeof deliveryItem>[0]);
  assert.equal(d("shift_end").fyi, true);
  assert.equal(d("line_daily").fyi, true);
  assert.equal(d("my_work").fyi, false);
  assert.equal(d("alert").fyi, false);
  assert.equal(d("alert").severity, "critical");
});
