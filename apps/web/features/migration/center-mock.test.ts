import { test } from "node:test";
import assert from "node:assert/strict";
import {
  mockCreateProject, mockCutover, mockDetect, mockDryRun, mockImport, mockListProjects, mockProgress, mockResync,
  mockSaveTemplate, mockSetPhase, resetMock,
} from "./center-mock";

test("the seeded demo has a CMMS project in parallel run with progress and open issues", () => {
  resetMock();
  const [mes, cmms] = mockListProjects();
  assert.equal(cmms.source, "maximo");
  assert.equal(mes.source, "ignition");
  const p = mockProgress(cmms.id);
  assert.deepEqual(p.phases.map((x) => x.state), ["done", "done", "current", "next", "later"]);
  assert.equal(p.steps_done.import, 1);
  assert.ok(p.counts.assets);
  assert.ok(p.open_issues.some((i) => i.entity === "assets" && i.kind === "rejected_rows"));
});

test("a new project walks discover -> dry run -> line pilot -> import -> parallel run -> re-sync", () => {
  resetMock();
  const p = mockCreateProject({ name: "UpKeep pilot", source: "upkeep", scope: "line", plant_id: "plant-akron", line_id: "line-a1" });
  assert.equal(p.phase, "discover");
  assert.equal(mockDetect(p.id, null).entity, "assets");
  mockSaveTemplate("upkeep", "assets", { external_id: "Asset ID" }, p.id);
  assert.equal(mockDetect(p.id, null).template_version, 1);
  assert.equal(mockDryRun(p.id, null, "a.csv").report.written, false);
  assert.throws(() => mockSetPhase(p.id, "parallel_run"), /first/);
  mockSetPhase(p.id, "line_pilot");
  assert.throws(() => mockSetPhase(p.id, "parallel_run"), /Import data/);
  assert.equal(mockImport(p.id, null, "a.csv").report.written, true);
  mockSetPhase(p.id, "parallel_run");
  const r = mockResync(p.id, null, "b.csv");
  assert.equal(r.after.in_sync, true);
  assert.equal(mockProgress(p.id).steps_done.resync, 1);
});

test("cut-over sign-off is recorded and optional", () => {
  resetMock();
  const [, cmms] = mockListProjects();
  const done = mockCutover(cmms.id, { move_first: ["troubleshooting"], stays_in_source: ["work_order_execution"], notes: "", sign_off: true });
  assert.ok(done.cutover.signed_off_at);
  const undone = mockCutover(cmms.id, { move_first: [], stays_in_source: [], notes: "", sign_off: false });
  assert.equal(undone.cutover.signed_off_at, undefined);
});
