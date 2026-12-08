import { test } from "node:test";
import assert from "node:assert/strict";
import { faultedNow, actionItemsText } from "./morning";
import type { LineLive, LiveMachine } from "../../features/live/types";

function machine(id: string, state: LiveMachine["state"], reason: string | null = null): LiveMachine {
  return {
    id, name: id, href: `/machines/${id}`, state, state_label: state, since: null, duration_seconds: null,
    reason_code: reason, reason_text: null, source: null, last_seen: null, stale: false, running_pct_today: null,
    downtime_minutes_today: null, stops_today: 0, parameters: [],
  };
}

function line(id: string, machines: LiveMachine[]): LineLive {
  const counts = { running: 0, stopped: 0, faulted: 0, idle: 0, unknown: 0 };
  for (const m of machines) counts[m.state] += 1;
  return {
    line: { id, name: `Line ${id}` }, as_of: "2026-12-08T06:00:00Z", day_start: "2026-12-08T00:00:00Z",
    refresh_seconds: 10, live_connected: true, counts, running_basis: "", machines,
  };
}

test("faulted now: counts across lines and links to the worst line, focused on its first faulted machine", () => {
  const s = faultedNow([
    line("a", [machine("m1", "running"), machine("m2", "faulted", "E-415")]),
    line("b", [machine("m3", "faulted"), machine("m4", "faulted"), machine("m5", "stopped")]),
  ]);
  assert.equal(s.count, 3);
  assert.equal(s.href, "/lines/b/live?machine=m3");
  assert.match(s.hint, /m3/);
});

test("faulted now: none faulted links to the first line's live view", () => {
  const s = faultedNow([line("a", [machine("m1", "running")])]);
  assert.equal(s.count, 0);
  assert.equal(s.href, "/lines/a/live");
  assert.equal(s.hint, "Nothing faulted on 1 line");
});

test("faulted now: no lines gives no link", () => {
  const s = faultedNow([]);
  assert.equal(s.count, 0);
  assert.equal(s.href, null);
});

test("action items: unknown when incidents are not connected", () => {
  assert.equal(actionItemsText(null), "—");
  assert.equal(actionItemsText(4), "4");
});
