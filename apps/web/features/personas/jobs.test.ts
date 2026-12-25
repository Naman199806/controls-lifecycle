import assert from "node:assert/strict";
import { test } from "node:test";
import { hidesFirstDay, isJob, JOB_LABEL, JOB_PERSONA, JOBS, landingForJob, needsJob, showsRoleBanner, stoppedNow, whoGivesJobs } from "./jobs";

test("the jobs, each with a label and the workspace it opens (same table as store.tenants)", () => {
  assert.deepEqual(JOBS, ["operator", "technician", "supervisor", "engineer", "manager", "quality", "controls"]);
  assert.deepEqual(JOBS.map((j) => JOB_LABEL[j]), ["Operator", "Technician", "Supervisor", "Engineer", "Manager", "Quality", "Controls"]);
  assert.deepEqual(JOBS.map((j) => JOB_PERSONA[j]), ["maintenance", "maintenance", "engineer", "engineer", "manager", "quality", "controls"]);
  assert.equal(isJob("operator"), true);
  assert.equal(isJob("owner"), false);
});

test("floor jobs never see the file import checklist", () => {
  assert.deepEqual(JOBS.filter(hidesFirstDay), ["operator", "technician", "supervisor"]);
  assert.equal(hidesFirstDay(null), false);
});

test("an operator lands on Home, which is their line; the others on their workspace", () => {
  assert.equal(landingForJob("operator", "l1"), "/");
  assert.equal(landingForJob("technician", "l1"), "/my-work");
  assert.equal(landingForJob("supervisor", "l1"), "/lines/l1");
  assert.equal(landingForJob("manager", "l1"), "/");
});

test("the company owner never gets the 'usually used by' banner", () => {
  assert.equal(showsRoleBanner("/floor", { role: "manager", admin: true }, "owner"), false);
  assert.equal(showsRoleBanner("/spares", { role: "manager", admin: false }, "member"), true);
});

test("the current stop is every stopped or faulted machine with a fresh reading", () => {
  const m = (name: string, state: string, stale = false) => ({ id: name, name, state, stale, since: "2026-12-20T10:00:00Z", reason_text: state === "faulted" ? "Jam" : null, reason_code: null });
  const got = stoppedNow([m("Filler", "running"), m("Capper", "faulted"), m("Labeler", "stopped"), m("Packer", "stopped", true)]);
  assert.deepEqual(got.map((s) => [s.name, s.reason]), [["Capper", "Jam"], ["Labeler", "No reason given"]]);
});

test("only a member without a job is told they have floor work only", () => {
  assert.equal(needsJob({ tenant_role: "member", job: null }), true);
  assert.equal(needsJob({ tenant_role: "member", job: "operator" }), false);
  for (const role of ["owner", "admin", "viewer"]) assert.equal(needsJob({ tenant_role: role, job: null }), false, role);
  assert.equal(needsJob(null), false);
});

test("who can give a job: owners first, by name, never an address", () => {
  const m = (role: string, name: string | null) => ({ role, name });
  assert.equal(whoGivesJobs([m("admin", "Ana Admin"), m("member", "Mo Member"), m("owner", "Olive Owner")]), "Olive Owner or Ana Admin");
  assert.equal(whoGivesJobs([m("owner", "o@plant.example"), m("admin", null)]), "An owner or admin of your company");
  assert.equal(whoGivesJobs([]), "An owner or admin of your company");
});

