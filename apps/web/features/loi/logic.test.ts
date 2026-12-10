import { test } from "node:test";
import assert from "node:assert/strict";
import {
  STATUS_LABEL, STATUS_ORDER, STATUS_TONE, actionsFor, criterionText, deckLine, emptyDraft, groupByStatus, parsePrice,
  sinceLabel, validateDraft,
} from "./logic";
import { MOCK_OPTIONS, mockLois, mockSummary } from "./mock";
import type { Loi } from "./types";

const loi = (over: Partial<Loi> = {}): Loi => ({ ...mockLois()[0], ...over });

test("status labels, tones and order", () => {
  assert.deepEqual(STATUS_ORDER, ["sent", "draft", "signed", "declined", "expired"]);
  assert.equal(STATUS_LABEL.sent, "Sent");
  assert.equal(STATUS_TONE.signed, "success");
  assert.equal(STATUS_TONE.declined, "danger");
});

test("deck line matches the API's wording", () => {
  assert.equal(deckLine(0), "No signed LOIs yet");
  assert.equal(deckLine(1), "1 signed LOI");
  assert.equal(deckLine(3), "3 signed LOIs");
});

test("days since sent reads in plain words, with the reminder after 7 days", () => {
  assert.equal(sinceLabel(loi({ status: "draft", days_since_sent: null, needs_reminder: false })), "Not sent");
  assert.equal(sinceLabel(loi({ status: "sent", days_since_sent: 0, needs_reminder: false })), "Sent today");
  assert.equal(sinceLabel(loi({ status: "sent", days_since_sent: 1, needs_reminder: false })), "1 day");
  assert.equal(sinceLabel(loi({ status: "sent", days_since_sent: 9, needs_reminder: true })), "9 days · follow up");
});

test("criterion sentences use the option text", () => {
  const spec = MOCK_OPTIONS.criteria.find((c) => c.key === "oee_change")!;
  assert.equal(criterionText({ key: "oee_change", target: 2.5 }, MOCK_OPTIONS), spec.sentence.replace("{target}", "2.5"));
  assert.equal(criterionText({ key: "discontinued_parts", target: 1200 }, MOCK_OPTIONS),
    "At least 1,200 discontinued parts found on the line");
});

test("actions follow the status", () => {
  assert.deepEqual(actionsFor("draft"), ["edit", "send", "declined"]);
  assert.deepEqual(actionsFor("sent"), ["email", "signed", "declined", "expired", "link"]);
  assert.deepEqual(actionsFor("expired"), ["send", "signed", "declined"]);
  assert.deepEqual(actionsFor("signed"), ["link"]);
  assert.deepEqual(actionsFor("declined"), []);
});

test("price input accepts whole dollars", () => {
  assert.equal(parsePrice("6000"), 6000);
  assert.equal(parsePrice(" $6,000 "), 6000);
  assert.equal(parsePrice(""), null);
  assert.equal(parsePrice("60.5"), null);
  assert.equal(parsePrice("-1"), null);
});

test("a draft needs plant, contact, email, line and start; targets are in range", () => {
  const d = emptyDraft(MOCK_OPTIONS, "2027-01-11");
  assert.equal(d.price, "6000");
  const errs = validateDraft(d, MOCK_OPTIONS);
  for (const k of ["plant_name", "contact_name", "contact_email", "line_name"] as const) assert.ok(errs[k], k);
  const ok = { ...d, plant_name: "P", contact_name: "C", contact_email: "c@x.test", line_name: "L",
    criteria: { time_to_fix: "20", oee_change: "" } };
  assert.deepEqual(validateDraft(ok, MOCK_OPTIONS), {});
  assert.ok(validateDraft({ ...ok, criteria: { time_to_fix: "101" } }, MOCK_OPTIONS).criteria);
  assert.ok(validateDraft({ ...ok, contact_email: "nope" }, MOCK_OPTIONS).contact_email);
});

test("letters group by status in the founder's order and the mock summary agrees", () => {
  const all = mockLois();
  const g = groupByStatus(all);
  assert.deepEqual(g.map((x) => x.status), STATUS_ORDER.filter((s) => all.some((l) => l.status === s)));
  const s = mockSummary();
  assert.equal(s.signed, all.filter((l) => l.status === "signed").length);
  assert.equal(s.deck_line, deckLine(s.signed));
  assert.ok(s.reminders.every((r) => r.needs_reminder));
});
