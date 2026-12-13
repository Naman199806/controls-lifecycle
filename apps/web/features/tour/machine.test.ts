import { test } from "node:test";
import assert from "node:assert/strict";
import {
  DEFAULT_DEVICE_PATH, IDLE, SEEN_KEY, activeSteps, devicePathFrom, keyAction, placePopover, progressLabel, readSeen, reduce,
  routeFound, routeMatches, startRequested, stepPath, writeSeen, type TourState, type TourStep,
} from "./machine";
import { MAX_TOUR_STEPS, TOUR_STEPS, tourStepsFor } from "./steps";
import { DEMO_LINE } from "../demo";
import { DEMO_PROFILE_KEY, clearDemoState, demoHomeProfile, isDemoKey } from "./demo-state";
import { readFileSync } from "node:fs";

const N = TOUR_STEPS.length;
const run = (index: number, device: string | null = null, dir?: 1 | -1): TourState =>
  (dir ? { status: "running", index, device, dir } : { status: "running", index, device });

const ALL = TOUR_STEPS;
const ctx = { devicePath: null };
const paths = (steps: TourStep[]) => steps.map((s) => stepPath(s, ctx));

test("the first-day tour: at most six steps, each short and plain", () => {
  assert.ok(ALL.length >= 1 && ALL.length <= MAX_TOUR_STEPS, `${ALL.length} steps`);
  assert.equal(activeSteps(ALL, () => false).length, ALL.length);
  const seen = new Set<string>();
  for (const s of ALL) {
    assert.ok(!seen.has(s.id), `duplicate id ${s.id}`);
    seen.add(s.id);
    assert.ok(s.title.length > 0 && s.title.length <= 40, s.title);
    assert.ok(!s.title.includes("!") && !s.body.includes("!"), "no exclamation marks");
    const sentences = s.body.split(/(?<=\.)\s+/).filter(Boolean);
    assert.ok(sentences.length >= 1 && sentences.length <= 2, `${s.id}: ${sentences.length} sentences`);
    assert.ok(s.target.length > 0);
  }
});

test("it starts on Home with the setup checklist, then walks files in, stops, spares, results, review", () => {
  assert.deepEqual(paths(ALL), ["/", "/add-data", "/incidents", "/spares", "/settings/plan", "/review"]);
  assert.equal(ALL[0].id, "home");
  assert.match(ALL[0].target[0], /first-day/);
  assert.match(ALL[1].body, /stop log, then work orders, the asset list, PLC exports, the storeroom list and manuals/);
});

test("no step is skipped or conditional, and the tour fills in and saves nothing", () => {
  assert.deepEqual(ALL.filter((s) => s.skipUnless || s.requires || s.fill), []);
});

test("every role gets the six steps, in its own order", () => {
  for (const role of [undefined, null, "manager", "maintenance", "line-owner"] as const) {
    const steps = tourStepsFor(role);
    assert.ok(steps.length > 0 && steps.length <= MAX_TOUR_STEPS, String(role));
    assert.deepEqual(steps.map((s) => s.id).sort(), ALL.map((s) => s.id).sort(), `${role}: the same six steps`);
  }
});

test("routeFound: a page that answers below 400 exists; 404 and network errors do not", () => {
  assert.equal(routeFound(200), true);
  assert.equal(routeFound(307), true);
  assert.equal(routeFound(404), false);
  assert.equal(routeFound(500), false);
  assert.equal(routeFound(null), false);
});

test("AI steps never claim compatibility and say a person decides", () => {
  const review = ALL.find((s) => s.id === "review")!;
  assert.match(review.body, /person/i);
  for (const s of ALL) assert.doesNotMatch(`${s.title} ${s.body}`, /AI[^.]*(compatible|safe to install)/i);
  for (const s of ALL) assert.doesNotMatch(s.body, /\b(write|download|push)s? (to|into) (the )?(PLC|MES|CMMS|robot)/i);
});

test("start, next, back and exit move through the steps and stop at the ends", () => {
  let s = reduce(IDLE, { type: "start" }, N);
  assert.deepEqual(s, run(0));
  s = reduce(s, { type: "back" }, N);
  assert.equal(s.index, 0, "back on the first step stays");
  s = reduce(s, { type: "next" }, N);
  assert.deepEqual(s, run(1, null, 1));
  s = reduce(s, { type: "back" }, N);
  assert.deepEqual(s, run(0, null, -1));
  for (let i = 0; i < N - 1; i++) s = reduce(s, { type: "next" }, N);
  assert.equal(s.index, N - 1);
  assert.deepEqual(reduce(s, { type: "next" }, N), IDLE, "next on the last step finishes");
  assert.deepEqual(reduce(run(3), { type: "exit" }, N), IDLE);
});

test("next/back/device do nothing while idle; start keeps the found device", () => {
  assert.deepEqual(reduce(IDLE, { type: "next" }, N), IDLE);
  assert.deepEqual(reduce(IDLE, { type: "back" }, N), IDLE);
  assert.deepEqual(reduce(IDLE, { type: "device", path: "/devices/X" }, N), IDLE);
  const s = reduce(run(1), { type: "device", path: "/devices/DO_Slot3" }, N);
  assert.equal(s.device, "/devices/DO_Slot3");
  assert.deepEqual(reduce(run(1), { type: "device", path: "javascript:alert(1)" }, N), run(1), "unsafe paths are ignored");
});

test("skip keeps going the way the visitor was going", () => {
  assert.deepEqual(reduce(run(3, null, 1), { type: "skip" }, N), run(4, null, 1));
  assert.deepEqual(reduce(run(3, null, -1), { type: "skip" }, N), run(2, null, -1));
  assert.deepEqual(reduce(run(3), { type: "skip" }, N), run(4, null, 1), "forward by default");
  assert.deepEqual(reduce(run(N - 1, null, 1), { type: "skip" }, N), IDLE, "a missing last step ends the tour");
  assert.deepEqual(reduce(run(0, null, -1), { type: "skip" }, N), run(1, null, 1), "a missing first step goes forward");
  assert.deepEqual(reduce(IDLE, { type: "skip" }, N), IDLE);
  // two missing use cases in a row while going back land on the one before them
  let s = run(5, null, -1);
  s = reduce(s, { type: "skip" }, N);
  s = reduce(s, { type: "skip" }, N);
  assert.deepEqual(s, run(3, null, -1));
});

test("goto clamps to the step range", () => {
  assert.equal(reduce(run(0), { type: "goto", index: 4 }, N).index, 4);
  assert.equal(reduce(run(0), { type: "goto", index: 99 }, N).index, N - 1);
  assert.equal(reduce(run(2), { type: "goto", index: -3 }, N).index, 0);
});

test("devicePathFrom accepts only same-site device links and drops the query", () => {
  assert.equal(devicePathFrom("/devices/Local"), "/devices/Local");
  assert.equal(devicePathFrom("/devices/DO%20Slot3?tab=x#y"), "/devices/DO%20Slot3");
  assert.equal(devicePathFrom("https://evil.example/devices/x"), null);
  assert.equal(devicePathFrom("//evil.example/devices/x"), null);
  assert.equal(devicePathFrom("/plants/x"), null);
  assert.equal(devicePathFrom(null), null);
  assert.equal(devicePathFrom("/devices/"), null);
});

test("stepPath uses the found device for function paths and returns fixed paths as they are", () => {
  const dev = { ...ALL[0], path: (c: { devicePath: string | null }) => `${c.devicePath ?? DEFAULT_DEVICE_PATH}?tab=x` };
  assert.equal(stepPath(dev, { devicePath: "/devices/DO_Slot3" }), "/devices/DO_Slot3?tab=x");
  assert.equal(stepPath(dev, { devicePath: null }), `${DEFAULT_DEVICE_PATH}?tab=x`);
  assert.equal(stepPath(ALL[1], { devicePath: "/devices/X" }), "/add-data");
});

test("routeMatches compares path (decoded, no trailing slash) and the step's query params only", () => {
  assert.ok(routeMatches("/", { pathname: "/", search: "?tour=1" }));
  assert.ok(routeMatches("/devices/DO%20Slot3?tab=lifecycle", { pathname: "/devices/DO Slot3", search: "tab=lifecycle&x=1" }));
  assert.ok(!routeMatches("/devices/Local?tab=lifecycle", { pathname: "/devices/Local", search: "" }));
  assert.ok(!routeMatches("/devices/Local?tab=lifecycle", { pathname: "/devices/Local", search: "?tab=migration" }));
  assert.ok(routeMatches("/review", { pathname: "/review/", search: "" }));
  assert.ok(!routeMatches("/review", { pathname: "/", search: "" }));
});

test("progressLabel reads naturally", () => {
  assert.equal(progressLabel(0, 8), "Step 1 of 8");
  assert.equal(progressLabel(7, 8), "Step 8 of 8");
});

test("keyboard: Escape exits, arrows move, but not while typing", () => {
  assert.deepEqual(keyAction("Escape", false), { type: "exit" });
  assert.deepEqual(keyAction("ArrowRight", false), { type: "next" });
  assert.deepEqual(keyAction("ArrowLeft", false), { type: "back" });
  assert.equal(keyAction("ArrowRight", true), null);
  assert.deepEqual(keyAction("Escape", true), { type: "exit" });
  assert.equal(keyAction("Enter", false), null);
});

test("?tour=1 starts the tour in mock mode, and with a real API only because it was typed by hand", () => {
  assert.equal(startRequested("?tour=1"), true);
  assert.equal(startRequested("tour=1&x=2"), true);
  assert.equal(startRequested("?tour=0"), false);
  assert.equal(startRequested(""), false);
});

function memoryStorage(): Storage {
  const m = new Map<string, string>();
  return {
    get length() { return m.size; }, clear: () => m.clear(), key: (i) => [...m.keys()][i] ?? null,
    getItem: (k) => m.get(k) ?? null, setItem: (k, v) => void m.set(k, String(v)), removeItem: (k) => void m.delete(k),
  };
}

test("seen flag round-trips and survives a storage that throws", () => {
  const st = memoryStorage();
  assert.equal(readSeen(st), false);
  writeSeen(st);
  assert.equal(readSeen(st), true);
  assert.equal(st.getItem(SEEN_KEY), "1");
  const broken = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); } } as unknown as Storage;
  assert.equal(readSeen(broken), false);
  assert.doesNotThrow(() => writeSeen(broken));
  assert.equal(readSeen(undefined), false);
  assert.doesNotThrow(() => writeSeen(undefined));
});

test("placePopover: bottom sheet below md, else below the target, above when no room, clamped to the viewport", () => {
  const pop = { width: 340, height: 180 };
  assert.deepEqual(placePopover({ top: 100, left: 10, width: 200, height: 50 }, { width: 390, height: 844 }, pop), { mode: "sheet" });
  const below = placePopover({ top: 100, left: 400, width: 200, height: 50 }, { width: 1440, height: 900 }, pop);
  assert.equal(below.mode, "popover");
  if (below.mode === "popover") { assert.equal(below.top, 100 + 50 + 12); assert.equal(below.left, 400); }
  const above = placePopover({ top: 700, left: 400, width: 200, height: 150 }, { width: 1440, height: 900 }, pop);
  if (above.mode === "popover") assert.equal(above.top, 700 - 12 - 180); else assert.fail("expected popover");
  const right = placePopover({ top: 100, left: 1400, width: 30, height: 20 }, { width: 1440, height: 900 }, pop);
  if (right.mode === "popover") assert.equal(right.left, 1440 - 16 - 340); else assert.fail("expected popover");
  const tall = placePopover({ top: -200, left: 300, width: 900, height: 2000 }, { width: 1440, height: 900 }, pop);
  if (tall.mode === "popover") { assert.ok(tall.top >= 16 && tall.top + 180 <= 900 - 16); } else assert.fail("expected popover");
});

test("reset demo clears only the demo's own keys, in every store, and survives a store that throws", () => {
  assert.ok(isDemoKey("cl.persona.v1") && isDemoKey("racklore.tour.seen") && isDemoKey("rl.locale"));
  assert.ok(!isDemoKey("sb-auth-token") && !isDemoKey("theme") && !isDemoKey("clipboard"));
  const local = memoryStorage();
  const session = memoryStorage();
  for (const k of ["cl.persona.v1", "racklore.tour.seen", "rl.locale", "racklore.hub.mock.v1", "sb-auth-token"]) local.setItem(k, "1");
  for (const k of ["cl.ingestResult", "cl.test.seeded", "other"]) session.setItem(k, "1");
  const broken = { get length() { throw new Error("denied"); }, key: () => null, removeItem: () => {} } as unknown as Storage;
  assert.equal(clearDemoState([local, session, broken, undefined]), 6);
  assert.deepEqual([local.getItem("sb-auth-token"), local.getItem("cl.persona.v1"), session.getItem("other")], ["1", null, "1"]);
});

test("the tour makes the demo user the engineer on the demo line so Home is the cockpit, keeping their other choices", () => {
  // Same key as features/personas/api.ts (read as text: that module needs the app's path aliases).
  const personas = readFileSync(new URL("../personas/api.ts", import.meta.url), "utf8");
  assert.match(personas, new RegExp(`PERSONA_STORAGE_KEY = "${DEMO_PROFILE_KEY.replace(/\./g, "\\.")}"`));
  const line = DEMO_LINE.id;
  assert.deepEqual(JSON.parse(demoHomeProfile(null, line)!), { persona: "engineer", home_line_id: line, auto: true });
  assert.deepEqual(JSON.parse(demoHomeProfile('{"persona":"manager","lines":["line-a3"]}', line)!),
    { persona: "engineer", home_line_id: line, lines: ["line-a3"], auto: true });
  assert.equal(demoHomeProfile(JSON.stringify({ persona: "engineer", home_line_id: line }), line), null, "already there");
  assert.deepEqual(JSON.parse(demoHomeProfile("{not json", line)!), { persona: "engineer", home_line_id: line, auto: true });
  assert.deepEqual(JSON.parse(demoHomeProfile("[1,2]", line)!), { persona: "engineer", home_line_id: line, auto: true });
  assert.deepEqual(JSON.parse(demoHomeProfile("x".repeat(3000), line)!), { persona: "engineer", home_line_id: line, auto: true });
});
