/** Brief 167: the demo agrees with itself. Every page that shows one of these numbers shows the same value, read
 *  from the same source. A plant manager who sees two numbers for one thing stops trusting all of them. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { mockCockpit } from "../../features/cockpit/mock";
import { mockFocusHome } from "../../features/focus/mock";
import { rankFixFirst } from "../../features/focus/fix-first";
import { DEMO_IMPACT } from "../../features/impact/demo";
import { mockList, resetMock } from "../../features/incidents/mock";
import { buildWorkList, workAnswer } from "../../features/lines/work-list";
import { mockPlans, seedPlans } from "../../features/plans/mock-plans";

const LINE = "line-a1";
const PLANT = { id: "p1", name: "Plant North", lines: [{ id: LINE, name: "Filler line 1" }] };
const MACHINES = [{ id: "mach-filler", name: "Filler PLC cell" }, { id: "mach-press", name: "Cap press" }, { id: "mach-robot", name: "Palletizing robot" }];

test("open stops: the line Overview, the Work page and the incident list read the same list", () => {
  resetMock();
  const overview = mockFocusHome(LINE).open_stops;
  const incidents = mockList(["open", "monitoring"]).filter((i) => i.line_id === LINE);
  const work = buildWorkList({ lineId: LINE, machines: MACHINES, incidents: mockList(), today: new Date() }).filter((w) => w.kind === "stop" && w.open);
  const key = (x: { id: string; fault_code: string | null }) => `${x.id}|${x.fault_code}`;
  assert.deepEqual(overview.map(key).sort(), incidents.map(key).sort());
  assert.equal(work.length, overview.length);
  assert.match(workAnswer(work), new RegExp(`^${overview.length} open: ${overview.length} stop`));
  assert.ok(overview.length >= 1);
});

test("biggest loss: Home and the line Overview name the same fault over the same window, and say the window", () => {
  const top = mockFocusHome(LINE).fix_first[0];
  const home = mockCockpit(LINE).losses;
  assert.equal(home.rows[0].label, top.fault);
  assert.equal(home.rows[0].minutes, top.downtime_minutes);
  assert.equal(home.rows[0].machine_name, top.machine);
  const win = mockFocusHome(LINE).loss_window;
  assert.ok(win && home.window);
  assert.equal(home.window, win.label);
  assert.match(win.label, /Last 7 days, \d+ \w+ to \d+ \w+/);
  // one function ranks them: the list is already in its order
  const ranked = rankFixFirst(mockFocusHome(LINE).fix_first.map((f) => ({ ...f, key: `${f.machine_id}|${f.fault}`, minutes: f.downtime_minutes })));
  assert.deepEqual(ranked.map((r) => r.fault), mockFocusHome(LINE).fix_first.map((f) => f.fault));
});

test("MTTR, repeat stops and downtime: the Overview and Results read rules.impact over the same windows", () => {
  const home = mockFocusHome(LINE);
  const n = (k: string) => home.numbers.find((x) => x.key === k)!;
  assert.equal(n("mttr_minutes").this_week, DEMO_IMPACT.pilot.mttr_minutes);
  assert.equal(n("mttr_minutes").baseline_week, DEMO_IMPACT.baseline.mttr_minutes);
  assert.equal(n("repeat_stops").this_week, DEMO_IMPACT.pilot.repeat_stops);
  assert.equal(n("repeat_stops").baseline_week, DEMO_IMPACT.baseline.repeat_stops);
  assert.equal(n("downtime_minutes").this_week, DEMO_IMPACT.pilot.downtime_minutes);
  assert.equal(n("downtime_minutes").baseline_week, DEMO_IMPACT.baseline.downtime_minutes);
  assert.deepEqual([home.week.since, home.week.until], [DEMO_IMPACT.pilot.start, DEMO_IMPACT.pilot.end]);
  assert.deepEqual([home.baseline.since, home.baseline.until], [DEMO_IMPACT.baseline.start, DEMO_IMPACT.baseline.end]);
  assert.deepEqual([home.week.stops, home.baseline.stops], [DEMO_IMPACT.pilot.stops, DEMO_IMPACT.baseline.stops]);

  const db = seedPlans("2027-01-28");
  const planId = mockPlans.plantPlan(db, PLANT).current!.id;
  const crit = mockPlans.plan(db, PLANT, planId).criteria.find((c) => c.key === "mttr_repeat_faults")!;
  const text = crit.evidence.map((e) => e.text).join(" ");
  assert.ok(text.includes(`${DEMO_IMPACT.baseline.mttr_minutes} min`), text);
  assert.ok(text.includes(`${DEMO_IMPACT.pilot.mttr_minutes} min`), text);
  assert.match(text, /3 Oct to 1 Nov/);
  assert.match(text, /2 Nov to 1 Dec/);
  assert.match(home.week.label, /2 Nov to 1 Dec/);
  assert.match(home.baseline.label, /3 Oct to 1 Nov/);
});
