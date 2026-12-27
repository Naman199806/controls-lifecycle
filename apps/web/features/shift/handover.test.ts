import { test } from "node:test";
import assert from "node:assert/strict";
import { buildHandover, dailyWindow, handoverText, needsAcknowledgement, handoverHref, legacyRedirect } from "./handover";
import { mockReport } from "./mock";
import type { ReportListItem } from "./types";

const item = (o: Partial<ReportListItem>): ReportListItem => ({
  id: "r", href: "", shift_name: "A", shift_day: "2026-12-08", start_at: "2026-12-08T06:00:00Z",
  end_at: "2026-12-08T14:00:00Z", status: "signed", red_tiles: [], ...o,
});

test("handover with open stops: minutes, top 3 causes, what is still open", () => {
  const h = buildHandover(mockReport());
  assert.equal(h.stopped.minutes, 40);
  assert.equal(h.stopped.count, 3);
  assert.equal(h.stopped.causes.length, 2);
  assert.match(h.stopped.causes[0].text, /Bottle jam/);
  assert.ok(h.open.some((f) => /Infeed jam/.test(f.text)));
  assert.ok(h.open.some((f) => /Replace infeed cam/.test(f.text)));
  assert.ok(h.fixed.some((f) => /1756-IF16/.test(f.text)));
  assert.ok(h.watch.some((f) => /Fill temp/.test(f.text)));
});

test("nothing is invented: an empty report gives empty sections", () => {
  const r = { ...mockReport(), sections: [], tiles: [] };
  const h = buildHandover(r);
  assert.equal(h.stopped.minutes, null);
  assert.deepEqual([h.stopped.causes, h.fixed, h.open, h.watch], [[], [], [], []]);
});

test("copy as text carries the same sections, the notes and the acknowledgement", () => {
  const r = { ...mockReport(), lead_notes: "Cam is worn", acknowledged_name: "Raj", acknowledged_at: "2026-12-08T14:05:00Z" };
  const t = handoverText(r, buildHandover(r));
  assert.match(t, /Handover: Filler line 1, shift A/);
  assert.match(t, /What stopped/);
  assert.match(t, /Still open/);
  assert.match(t, /Notes from the outgoing supervisor\n- Cam is worn/);
  assert.match(t, /Acknowledged by Raj/);
});

test("unacknowledged: signed reports wait for the incoming supervisor; drafts and acknowledged do not", () => {
  const list = [item({ id: "1", status: "signed" }), item({ id: "2", status: "acknowledged" }), item({ id: "3", status: "draft" })];
  assert.deepEqual(needsAcknowledgement(list).map((r) => r.id), ["1"]);
});

test("daily view covers the shifts that ended in the last 24 h", () => {
  const now = "2026-12-09T08:00:00Z";
  const list = [
    item({ id: "old", end_at: "2026-12-08T06:00:00Z" }),
    item({ id: "a", end_at: "2026-12-08T14:00:00Z" }),
    item({ id: "c", end_at: "2026-12-09T06:00:00Z" }),
  ];
  assert.deepEqual(dailyWindow(list, now).map((r) => r.id), ["a", "c"]);
});

test("old URLs go to the handover", () => {
  assert.equal(handoverHref("l 1"), "/lines/l%201/shift");
  assert.equal(handoverHref("l1", { day: true }), "/lines/l1/shift?view=day");
  assert.equal(legacyRedirect("l1", null), "/lines/l1/shift?view=day");
  assert.equal(legacyRedirect("l1", "tv"), "/lines/l1/shift?view=day&screen=tv");
});

test("each shift of the day has its own mock report id (no duplicate React keys on the daily view)", async () => {
  const { mockOverview, mockReportById } = await import("./mock");
  const rows = mockOverview("line-a1", "Filler line 1").reports;
  const ids = rows.map((r) => mockReportById(r.id).id);
  assert.deepEqual(ids, rows.map((r) => r.id));
  assert.equal(new Set(ids).size, rows.length);
});

test("copy as text says what was not read, and nothing when nothing is missing (brief 358)", () => {
  const r = mockReport();
  assert.doesNotMatch(handoverText(r, buildHandover(r)), /not read/);
  const short = { ...r, not_read: { machines: ["Filler"], gaps: [{ start: "2026-12-08T07:00:00Z", end: "2026-12-08T08:30:00Z", reason: "the link dropped" }] } };
  assert.match(handoverText(short, buildHandover(short)), /Part of this shift was not read: 1\.5 h \(Filler\)\. The numbers are from the rest\./);
});
