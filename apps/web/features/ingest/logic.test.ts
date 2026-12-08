import { test } from "node:test";
import assert from "node:assert/strict";
import { MOCK_RESULT } from "../../lib/mock";
import { ACCEPT_ATTR, demoLifecycleOf, fileProblem, machineNameFromFile, summarize } from "./logic";
import {
  clearOnboarding, finishHref, INITIAL_ONBOARDING, loadOnboarding, ONBOARDING_KEY, saveOnboarding, STEP_LABELS,
} from "./onboarding-state";

function memStore() {
  const m = new Map<string, string>();
  return {
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => { m.set(k, v); },
    removeItem: (k: string) => { m.delete(k); },
    raw: m,
  };
}

test("accepted formats: L5X, AML and GX Works CSV, case-insensitive", () => {
  assert.equal(ACCEPT_ATTR, ".l5x,.aml,.csv");
  assert.equal(fileProblem({ name: "Line3.L5X", size: 10 }), null);
  assert.equal(fileProblem({ name: "hw.aml", size: 10 }), null);
  assert.equal(fileProblem({ name: "gx.CSV", size: 10 }), null);
  assert.match(fileProblem({ name: "project.ACD", size: 10 })!, /Unsupported file type. Use L5X, AML, GX Works CSV/);
  assert.match(fileProblem({ name: "a.l5x", size: 0 })!, /empty/);
  assert.match(fileProblem({ name: "a.l5x", size: 51 * 1024 * 1024 })!, /50 MB/);
});

test("machine name defaults to the file stem", () => {
  assert.equal(machineNameFromFile("Filler_Line3.L5X"), "Filler_Line3");
  assert.equal(machineNameFromFile("C:\\exports\\Press 4.aml"), "Press 4");
  assert.equal(machineNameFromFile(".csv"), "New machine");
});

test("summary counts End of Life and Discontinued; unknown is separate", () => {
  const s = summarize(MOCK_RESULT.devices, demoLifecycleOf);
  assert.deepEqual(s, { devices: 5, endOfLife: 1, discontinued: 1, unknown: 0 });
  assert.deepEqual(summarize(MOCK_RESULT.devices, () => "unknown"), { devices: 5, endOfLife: 0, discontinued: 0, unknown: 5 });
  assert.deepEqual(summarize([], demoLifecycleOf), { devices: 0, endOfLife: 0, discontinued: 0, unknown: 0 });
});

test("onboarding state survives a round trip and refresh", () => {
  const store = memStore();
  assert.deepEqual(loadOnboarding(store), INITIAL_ONBOARDING);
  const s = { ...INITIAL_ONBOARDING, step: 2 as const, companyName: "Acme", tenantId: "t1" };
  saveOnboarding(store, s);
  assert.deepEqual(loadOnboarding(store), s);
  clearOnboarding(store);
  assert.deepEqual(loadOnboarding(store), INITIAL_ONBOARDING);
});

test("onboarding state tolerates bad JSON, bad fields and throwing storage", () => {
  const store = memStore();
  store.raw.set(ONBOARDING_KEY, "{not json");
  assert.deepEqual(loadOnboarding(store), INITIAL_ONBOARDING);
  store.raw.set(ONBOARDING_KEY, JSON.stringify({ step: 9, companyName: 4, plantId: "" }));
  assert.deepEqual(loadOnboarding(store), INITIAL_ONBOARDING);
  const broken = {
    getItem: () => { throw new Error("blocked"); },
    setItem: () => { throw new Error("blocked"); },
    removeItem: () => { throw new Error("blocked"); },
  };
  assert.deepEqual(loadOnboarding(broken), INITIAL_ONBOARDING);
  assert.doesNotThrow(() => saveOnboarding(broken, INITIAL_ONBOARDING));
  assert.doesNotThrow(() => clearOnboarding(broken));
  assert.deepEqual(loadOnboarding(null), INITIAL_ONBOARDING);
});

test("finish lands on the imported machine, else /plants", () => {
  assert.equal(finishHref({ machineId: "mach-7" }), "/machines/mach-7");
  assert.equal(finishHref({ machineId: null }), "/plants");
});

test("onboarding has a fourth step, Your first report, that survives a refresh", () => {
  const store = memStore();
  assert.equal(STEP_LABELS[3], "Add your first data");
  assert.equal(STEP_LABELS[4], "Your first report");
  const s = { ...INITIAL_ONBOARDING, step: 4 as const, plantId: "p1", firstSource: "assets" as const };
  saveOnboarding(store, s);
  assert.deepEqual(loadOnboarding(store), s);
  store.raw.set(ONBOARDING_KEY, JSON.stringify({ ...s, firstSource: "fax" }));
  assert.equal(loadOnboarding(store).firstSource, null);
});
