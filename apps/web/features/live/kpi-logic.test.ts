import { test } from "node:test";
import assert from "node:assert/strict";
import {
  DEFAULT_PUSH, cardKey, crewText, freshnessText, inQuietHours, isOld, lastFixText, toPercent, reconcileText, shouldPush,
  ticketHref, validatePushPrefs, validateThresholds,
} from "./kpi-logic";
import { LIVE_KPI_FIXTURES } from "./kpi-fixtures";
import { liveKpisMock } from "./kpi-mock";
import type { ActNow } from "./kpi-types";

const card = LIVE_KPI_FIXTURES.stopped.act_now as unknown as ActNow;
const k = { as_of: "2026-12-01T09:10:00Z", refresh_seconds: 10, closed: false };

test("numbers older than three refreshes say so", () => {
  const t0 = Date.parse(k.as_of);
  assert.equal(isOld(k, t0 + 29_000), false);
  assert.equal(isOld(k, t0 + 31_000), true);
  assert.match(freshnessText(k, t0 + 5_000), /Live, updated every 10 s/);
  assert.match(freshnessText(k, t0 + 60_000), /60 s old/);
  assert.match(freshnessText({ ...k, closed: true }, t0 + 9e6), /end-of-shift/);
});

test("ratio to percent keeps no-data as null", () => {
  assert.equal(toPercent(0.5), 50);
  assert.equal(toPercent(null), null);
});

test("the ticket link carries machine, fault and title", () => {
  const h = ticketHref(card.ticket);
  assert.match(h, /^\/tickets\/new\?/);
  assert.match(h, /machine=filler/);
  assert.match(h, /fault=JAM/);
});

test("crew and last-fix wording", () => {
  assert.equal(crewText([]), "Nobody is clocked on for this shift");
  assert.equal(crewText(["A", "B", "C", "D", "E"]), "A, B, C and 2 more");
  assert.match(lastFixText(card.last_fix), /Replaced infeed star wheel/);
  assert.match(lastFixText(null), /No past fix/);
});

test("thresholds are bounded", () => {
  assert.equal(validateThresholds({ default_stop_minutes: 10, behind_plan_pct: 10, min_history: 3 }), null);
  assert.match(validateThresholds({ default_stop_minutes: 0, behind_plan_pct: 10, min_history: 3 }) ?? "", /1440/);
  assert.match(validateThresholds({ default_stop_minutes: 10, behind_plan_pct: 101, min_history: 3 }) ?? "", /100/);
  assert.match(validateThresholds({ default_stop_minutes: 10, behind_plan_pct: 10, min_history: 1 }) ?? "", /20/);
});

test("quiet hours run across midnight and follow the offset", () => {
  const p = { quiet_start: "22:00", quiet_end: "06:00", utc_offset_minutes: 0 };
  assert.equal(inQuietHours(p, new Date("2026-12-01T23:30:00Z")), true);
  assert.equal(inQuietHours(p, new Date("2026-12-01T05:59:00Z")), true);
  assert.equal(inQuietHours(p, new Date("2026-12-01T06:00:00Z")), false);
  assert.equal(inQuietHours(p, new Date("2026-12-01T12:00:00Z")), false);
  assert.equal(inQuietHours({ ...p, utc_offset_minutes: 120 }, new Date("2026-12-01T20:30:00Z")), true);   // 22:30 local
  assert.equal(inQuietHours({ ...p, quiet_start: null, quiet_end: null }, new Date("2026-12-01T23:30:00Z")), false);
});

test("push is opt-in, respects quiet hours and fires once per stop", () => {
  const day = new Date("2026-12-01T12:00:00Z"), night = new Date("2026-12-01T23:00:00Z");
  const on = { ...DEFAULT_PUSH, enabled: true };
  assert.equal(shouldPush(card, DEFAULT_PUSH, day, new Set()), false);       // not opted in
  assert.equal(shouldPush(card, on, day, new Set()), true);
  assert.equal(shouldPush(card, on, night, new Set()), false);                // quiet hours
  assert.equal(shouldPush(card, on, day, new Set([cardKey(card)])), false);   // already sent
  assert.equal(shouldPush(null, on, day, new Set()), false);
});

test("push preferences are validated", () => {
  assert.equal(validatePushPrefs(DEFAULT_PUSH), null);
  assert.match(validatePushPrefs({ ...DEFAULT_PUSH, quiet_end: null }) ?? "", /both/);
  assert.match(validatePushPrefs({ ...DEFAULT_PUSH, quiet_start: "25:00" }) ?? "", /HH:MM/);
});

test("reconciliation wording", () => {
  assert.match(reconcileText({ checked: false, ok: true, difference: 0, difference_pct: null, health_item: null }), /not cross-checked/);
  assert.match(reconcileText(LIVE_KPI_FIXTURES.healthy.reconciliation as never), /matches/);
  assert.match(reconcileText(LIVE_KPI_FIXTURES.stopped.reconciliation as never), /PLC/);
});

test("the mock serves the generated numbers, stamped with the clock, and the card alternates with the quarter hour", () => {
  const a = liveKpisMock("l1", "Line 1", Date.parse("2026-12-01T08:05:00Z"));
  const b = liveKpisMock("l1", "Line 1", Date.parse("2026-12-01T08:20:00Z"));
  assert.equal(a.act_now, null);
  assert.equal(b.act_now?.kind, "machine_stopped");
  assert.equal(a.as_of, "2026-12-01T08:05:00.000Z");
  assert.equal(a.line.id, "l1");
});

test("the generated stopped scenario has what the brief asks the card to say", () => {
  assert.ok(card.stopped_minutes! > card.usual_minutes!);
  assert.ok(card.last_fix && card.last_fix.href);
  assert.ok(card.on_shift.length > 0);
});

test("nothing in the live KPI code writes to a plant system: the only write is the line's own thresholds", async () => {
  const { readFileSync } = await import("node:fs");
  const src = ["kpi-api.ts", "kpi-panel.tsx", "act-now-card.tsx", "kpi-logic.ts"].map((f) => readFileSync(new URL(`./${f}`, import.meta.url), "utf8")).join("\n");
  assert.equal((src.match(/api\.(post|patch|delete)\b/g) ?? []).length, 0);
  assert.deepEqual(src.match(/api\.put<[^>]*>\(`([^`]+)`/g), ["api.put<Thresholds>(`/lines/${enc(lineId)}/live-thresholds`"]);
});
