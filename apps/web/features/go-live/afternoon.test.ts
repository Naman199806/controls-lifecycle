import { test } from "node:test";
import assert from "node:assert/strict";
import { buildAfternoon } from "./afternoon";
import { emptyFacts, liveFacts } from "./checklist-mock";

const by = (f = emptyFacts(), line: Parameters<typeof buildAfternoon>[1] = null) => Object.fromEntries(buildAfternoon(f, line).items.map((i) => [i.key, i]));

test("six items in the order of the install; an empty plant has only the plant name", () => {
  const a = buildAfternoon({ ...emptyFacts(), plant_name: "" }, null);
  assert.deepEqual(a.items.map((i) => i.key), ["plant", "lines", "people", "connection", "first_stop", "baseline"]);
  assert.equal(a.done, 0);
  assert.equal(a.next?.key, "plant");
  for (const i of a.items) { assert.ok(i.missing); assert.ok(i.action.href.startsWith("/")); }
});

test("lines: a line without stations is partial; stations and machines make it done", () => {
  assert.equal(by({ ...emptyFacts(), lines_total: 1, lines_set_up: 0 }).lines.status, "partial");
  assert.equal(by({ ...emptyFacts(), lines_total: 1, lines_set_up: 1 }).lines.status, "done");
});

test("people: two invited, not one", () => {
  assert.equal(by({ ...emptyFacts(), people_invited: 1 }).people.status, "partial");
  assert.equal(by({ ...emptyFacts(), people_invited: 2 }).people.status, "done");
});

test("connection is healthy only with a live value, not when merely configured", () => {
  assert.equal(by({ ...emptyFacts(), connections_mapped: 1, signals_mapped: 4, signals_live: 0 }).connection.status, "partial");
  assert.match(by({ ...emptyFacts(), connections_mapped: 1, signals_mapped: 4 }).connection.missing!, /no signal has sent a value/);
  assert.equal(by({ ...emptyFacts(), connections_mapped: 1, signals_mapped: 4, signals_live: 3 }).connection.status, "done");
  assert.equal(by({ ...emptyFacts(), connections_mapped: 0, signals_mapped: 0 }).connection.action.label, "Install the collector");
});

test("first stop and baseline come from the line's record, and the baseline waits for a stop", () => {
  const f = { ...emptyFacts(), line_id: "l1" };
  assert.equal(by(f, null).first_stop.status, "todo");
  assert.equal(by(f, { first_stop: "2026-12-01", baseline_locked_on: null }).first_stop.status, "done");
  assert.match(by(f, { first_stop: null, baseline_locked_on: null }).baseline.missing!, /Needs stops first/);
  assert.equal(by(f, { first_stop: "2026-12-01", baseline_locked_on: "2026-12-02" }).baseline.status, "done");
  assert.equal(by(f, { first_stop: "2026-12-01", baseline_locked_on: "2026-12-02" }).baseline.missing, null);
});

test("simulated data is labelled on the items it touches", () => {
  const f = liveFacts({ data_simulated: true, line_id: "l1" });
  const i = by(f, { first_stop: "2026-12-01", baseline_locked_on: null });
  assert.equal(i.connection.simulated, true);
  assert.equal(i.first_stop.simulated, true);
  assert.equal(by({ ...f, data_simulated: false }, { first_stop: "2026-12-01", baseline_locked_on: null }).connection.simulated, false);
});

test("a fully live plant is six of six", () => {
  const f = liveFacts({ line_id: "l1", people_invited: 3, lines_total: 1, lines_set_up: 1 });
  const a = buildAfternoon(f, { first_stop: "2026-12-01", baseline_locked_on: "2026-12-02" });
  assert.equal(a.done, 6);
  assert.equal(a.next, null);
});
