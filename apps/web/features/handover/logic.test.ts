import assert from "node:assert/strict";
import { test } from "node:test";
import { canAcknowledge, canSign, defaultWindow, groupItems, handoverHref, statusText, waitingText } from "./logic";
import type { Handover, HandoverItem } from "./types";

const item = (kind: HandoverItem["kind"], rank: number): HandoverItem =>
  ({ kind, rank, text: `${kind} ${rank}`, minutes: null, safety: kind === "safety", source_kind: "x", source_id: String(rank), href: "/x" });

test("items are grouped in reading order and empty groups are dropped", () => {
  const g = groupItems([item("fix", 4), item("loss", 3), item("down", 1), item("loss", 2)]);
  assert.deepEqual(g.map((x) => x.kind), ["down", "loss", "fix"]);
  assert.deepEqual(g[1].items.map((i) => i.rank), [3, 2]);
});

test("waiting text says overdue past the deadline and switches to hours", () => {
  assert.equal(waitingText({ minutes_waiting: 12, overdue: false }), "Waiting 12 min");
  assert.equal(waitingText({ minutes_waiting: 45, overdue: true }), "Waiting 45 min, overdue");
  assert.equal(waitingText({ minutes_waiting: 130, overdue: true }), "Waiting 2 h, overdue");
});

test("the default window is the last 8 hours, named by when it started", () => {
  const w = defaultWindow(new Date("2026-12-01T14:00:00Z"));
  assert.equal(w.start_at, "2026-12-01T06:00:00.000Z");
  assert.equal(w.shift_name, "Early");
  assert.equal(defaultWindow(new Date("2026-12-02T06:00:00Z")).shift_name, "Night");
});

test("signing and acknowledging need a name and the server's permission", () => {
  const h = { can_sign: true, can_acknowledge: false } as Handover;
  assert.ok(canSign(h, "Ana") && !canSign(h, "  ") && !canAcknowledge(h, "Ana"));
});

test("hrefs and status text", () => {
  assert.equal(handoverHref("l 1", "h/1"), "/lines/l%201/handover?id=h%2F1");
  assert.equal(handoverHref("l1"), "/lines/l1/handover");
  assert.match(statusText("signed"), /waiting/);
});
