import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { andonStatus, currentStop, driftOffset, DRIFT_EVERY_MS, isStale, MAIN_NUMBER_PX, openDowntimeMinutes, planPct, shiftStart, timerText, tokenFrom, type ScreenMachine } from "./logic";
import { sampleScreen } from "./sample";

const m = (over: Partial<ScreenMachine>): ScreenMachine => ({ id: "x", name: "M", open_faults: 0, top_title: null, top_code: null, top_severity: null, top_started_at: null, ...over });
const T = (s: string) => new Date(s);

describe("andon status", () => {
  it("is running with no open fault", () => assert.equal(andonStatus([m({})]), "ok"));
  it("is stopped for a critical or high fault", () => {
    assert.equal(andonStatus([m({ open_faults: 1, top_severity: 1 })]), "stop");
    assert.equal(andonStatus([m({ open_faults: 1, top_severity: 2 })]), "stop");
  });
  it("is a warning for a lower fault", () => assert.equal(andonStatus([m({ open_faults: 1, top_severity: 3 })]), "warn"));
});

describe("current stop", () => {
  it("takes the worst, then the oldest", () => {
    const a = m({ id: "a", open_faults: 1, top_severity: 3, top_started_at: "2026-12-08T05:00:00Z" });
    const b = m({ id: "b", open_faults: 1, top_severity: 1, top_started_at: "2026-12-08T06:00:00Z" });
    const c = m({ id: "c", open_faults: 1, top_severity: 1, top_started_at: "2026-12-08T05:30:00Z" });
    assert.equal(currentStop([a, b, c])?.id, "c");
    assert.equal(currentStop([m({})]), null);
  });
});

describe("shift and timers", () => {
  it("finds the shift start", () => {
    assert.equal(shiftStart(T("2026-12-08T15:30:00")).getHours(), 14);
    assert.equal(shiftStart(T("2026-12-08T03:10:00")).getDate(), 7);
    assert.equal(shiftStart(T("2026-12-08T03:10:00")).getHours(), 22);
  });
  it("counts open downtime from the shift start at the earliest", () => {
    const now = T("2026-12-08T15:00:00");
    const long = m({ open_faults: 1, top_started_at: T("2026-12-08T12:00:00").toISOString() });
    const short = m({ open_faults: 1, top_started_at: T("2026-12-08T14:40:00").toISOString() });
    assert.equal(openDowntimeMinutes([long, short], now), 60 + 20);
  });
  it("formats the timer", () => {
    const n = T("2026-12-08T10:00:00Z");
    assert.equal(timerText("2026-12-08T09:47:51Z", n), "12:09");
    assert.equal(timerText("2026-12-08T08:54:51Z", n), "1:05:09");
  });
  it("plan percent", () => { assert.equal(planPct(312, 400), 78); assert.equal(planPct(5, 0), 0); });
});

describe("burn-in safety", () => {
  it("moves every 10 minutes and stays within 20 px", () => {
    const t0 = 1_000 * DRIFT_EVERY_MS;
    assert.notDeepEqual(driftOffset(t0), driftOffset(t0 + DRIFT_EVERY_MS));
    assert.deepEqual(driftOffset(t0), driftOffset(t0 + DRIFT_EVERY_MS - 1));
    for (let i = 0; i < 12; i++) { const o = driftOffset(t0 + i * DRIFT_EVERY_MS); assert.ok(Math.abs(o.x) <= 20 && Math.abs(o.y) <= 20); }
  });
  it("is stale after two minutes without data", () => {
    assert.equal(isStale(1000, 1000 + 60_000), false);
    assert.equal(isStale(1000, 1000 + 130_000), true);
    assert.equal(isStale(null, 5), true);
  });
});

describe("screen token", () => {
  it("accepts only embed-shaped tokens", () => {
    assert.equal(tokenFrom("?t=emb_abcdefgh1234"), "emb_abcdefgh1234");
    assert.equal(tokenFrom("?k=emb_abcdefgh1234"), "emb_abcdefgh1234");
    assert.equal(tokenFrom("?t=nope"), null);
    assert.equal(tokenFrom(""), null);
  });
  it("is read-only: the data module can only GET", () => {
    const src = readFileSync(new URL("./api.ts", import.meta.url), "utf8");
    assert.doesNotMatch(src, /\.(post|put|patch|delete)\s*[<(]/);
    assert.match(src, /method: "GET"/);
    assert.match(src, /credentials: "omit"/);
    const ui = readFileSync(new URL("./screen.tsx", import.meta.url), "utf8");
    assert.doesNotMatch(ui, /<button|<form|<input|onClick|\.post\(|fetch\(/);
  });
});

describe("screen content", () => {
  it("main numbers are at least 48 px", () => assert.ok(MAIN_NUMBER_PX >= 48));
  it("sample data has every tile", () => {
    const s = sampleScreen("l", T("2026-12-08T10:00:00Z"));
    assert.ok(s.shift && s.shift.plan > 0 && s.shift.next_changeover);
    assert.equal(andonStatus(s.line.machines), "stop");
  });
});
