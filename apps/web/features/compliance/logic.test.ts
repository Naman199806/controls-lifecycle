import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ENERGY_KINDS, LOTO_STATUS, actionLabel, auditQuery, coverageGaps, csvName, energyLabel, evidenceCounts, fmtTime,
  lockFormError, nextLotoStep, personLabel, releaseNeedsNote, sourceNote, templateError,
} from "./logic";
import { MOCK_AUDIT, MOCK_EVIDENCE, MOCK_LOTO, mockIncidentLoto } from "./mock";

test("audit query drops empty filters and keeps the rest", () => {
  const { query, error } = auditQuery({ q: "  ", line_id: "L1", since: "2026-12-01", source: "db" });
  assert.equal(error, null);
  assert.deepEqual(query, { line_id: "L1", since: "2026-12-01", source: "db" });
});

test("audit query rejects a reversed or malformed range", () => {
  assert.match(auditQuery({ since: "2026-12-08", until: "2026-12-01" }).error ?? "", /after the end/);
  assert.match(auditQuery({ since: "08/12/2026" }).error ?? "", /YYYY-MM-DD/);
  assert.match(auditQuery({ q: "x".repeat(201) }).error ?? "", /too long/);
  assert.equal(auditQuery({ since: "2026-12-01", until: "2026-12-01" }).error, null);
});

test("action labels read as plain sentences", () => {
  assert.equal(actionLabel({ action: "problem_report.approved", source: "db", method: null, route: null }), "Problem report approved");
  assert.equal(actionLabel({ action: "loto_record.released", source: "db", method: null, route: null }), "LOTO record released");
  assert.equal(actionLabel({ action: "api_key.revoked", source: "db", method: null, route: null }), "API key revoked");
  assert.equal(actionLabel({ action: "POST /loto/{record_id}/verify", source: "api", method: "POST", route: "/loto/{record_id}/verify" }),
    "POST /loto/{record_id}/verify");
  assert.equal(actionLabel({ action: "brand_new.thing_done", source: "db", method: null, route: null }), "brand new thing done");
});

test("LOTO steps follow locked -> verified -> released", () => {
  assert.equal(nextLotoStep({ status: "locked" }), "verify");
  assert.equal(nextLotoStep({ status: "verified" }), "release");
  assert.equal(nextLotoStep({ status: "released" }), null);
  assert.equal(releaseNeedsNote({ status: "locked" }), true);
  assert.equal(releaseNeedsNote({ status: "verified" }), false);
});

test("every LOTO status has a text label and a distinct glyph", () => {
  const all = Object.values(LOTO_STATUS);
  assert.ok(all.every((s) => s.label && s.glyph));
  assert.equal(new Set(all.map((s) => s.glyph)).size, all.length);
});

test("energy kinds match the API's list and read without the hint", () => {
  assert.equal(ENERGY_KINDS.length, 10);
  assert.equal(energyLabel("stored_electrical"), "Stored electrical");
  assert.equal(energyLabel("pneumatic"), "Pneumatic");
  assert.equal(energyLabel("unknown_kind"), "unknown_kind");
});

test("lockout and template forms explain what is missing", () => {
  assert.match(lockFormError("", [{ person: "A", lock_no: "1" }]) ?? "", /why/);
  assert.match(lockFormError("Die change", [{ person: "", lock_no: "" }]) ?? "", /at least one padlock/);
  assert.match(lockFormError("Die change", [{ person: "A", lock_no: "" }]) ?? "", /person and a lock number/);
  assert.equal(lockFormError("Die change", [{ person: "A", lock_no: "L-7" }, { person: "", lock_no: "" }]), null);
  assert.match(templateError([]) ?? "", /at least one/);
  assert.match(templateError([{ label: "Main", isolation_point: "" }]) ?? "", /where it is isolated/);
  assert.equal(templateError([{ label: "Main", isolation_point: "Q1" }]), null);
});

test("evidence counts and gaps", () => {
  const c = evidenceCounts(MOCK_EVIDENCE);
  assert.equal(c.approved + c.pending, MOCK_EVIDENCE.items.length);
  assert.ok(c.pending >= 1);
  const gaps = coverageGaps(MOCK_EVIDENCE);
  assert.ok(gaps.every((g) => g.records === 0));
  assert.ok(gaps.some((g) => g.clause === "7.2"));
  assert.equal(sourceNote("not_installed"), "Not installed yet");
  assert.equal(sourceNote("ok"), null);
});

test("people, times and file names", () => {
  assert.equal(personLabel(null), "System");
  assert.equal(personLabel("3f2a9c00-0000-0000-0000-000000000000"), "User 3f2a…");
  assert.equal(personLabel("u1", { u1: "Ana Silva" }), "Ana Silva");
  assert.equal(fmtTime("2026-12-08T06:10:00Z"), "2026-12-08 06:10 UTC");
  assert.equal(fmtTime(null), "–");
  assert.equal(csvName(new Date("2026-12-08T10:00:00Z")), "audit-2026-12-08.csv");
});

test("mock data covers every state the screens show", () => {
  assert.ok(MOCK_AUDIT.items.some((e) => e.source === "api") && MOCK_AUDIT.items.some((e) => e.source === "db"));
  assert.deepEqual(new Set(MOCK_LOTO.items.map((r) => r.status)), new Set(["locked", "verified", "released"]));
  assert.ok(MOCK_LOTO.items.every((r) => r.controls_equipment === false));
  const p = mockIncidentLoto("i1");
  assert.equal(p.prompt.needed, true);
  assert.match(p.prompt.source, /1910\.147/);
});
