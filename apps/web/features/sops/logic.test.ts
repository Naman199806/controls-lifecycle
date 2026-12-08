import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_MATRIX, DEMO_OPL_APPROVED, DEMO_SOP_APPROVED, DEMO_SOP_DRAFT } from "./demo-data";
import {
  addStep, blockingCount, cellOf, countByStatus, filterSops, gapFor, insertLotoBeforeWork, itemOrigin, linesOf, moveStep,
  peopleByShift, proposalCount, removeStep, shiftLabel, shortSkillName, skillGroups, sopHref, statusActions, stepIssues,
} from "./logic";

test("demo data comes from the real rules: approved ones pass, the AI draft is blocked on LOTO", () => {
  assert.equal(DEMO_SOP_APPROVED.check.ready, true);
  assert.equal(DEMO_OPL_APPROVED.check.ready, true);
  assert.equal(DEMO_SOP_DRAFT.check.ready, false);
  assert.ok(DEMO_SOP_DRAFT.check.issues.some((i) => i.code === "no_loto"));
  assert.ok(DEMO_SOP_DRAFT.draft.dropped.some((d) => /guard|interlock/.test(d.reason)));
  assert.ok(blockingCount(DEMO_SOP_DRAFT) >= 1);
  assert.equal(DEMO_SOP_APPROVED.doc.steps.findIndex((s) => s.kind === "isolate") <
    DEMO_SOP_APPROVED.doc.steps.findIndex((s) => s.kind === "hands_on"), true);
});

test("item origin: AI or record while unchanged, the person once edited", () => {
  const x = DEMO_SOP_APPROVED;
  const step = x.doc.steps[2];
  assert.equal(itemOrigin(x, "steps[2]", step, step), "ai");
  assert.equal(itemOrigin(x, "steps[2]", { ...step, text: "changed" }, step), "person");
  assert.equal(itemOrigin(x, "parts[0]", x.doc.parts[0], x.doc.parts[0]), "record");
  assert.equal(itemOrigin(x, "nope", 1, 1), null);
});

test("step editing: add, insert LOTO before the first hands-on step, move, remove", () => {
  const doc = DEMO_SOP_DRAFT.doc;
  const first = doc.steps.findIndex((s) => s.kind === "hands_on");
  const fixed = insertLotoBeforeWork(doc);
  assert.equal(fixed.steps[first].kind, "isolate");
  assert.equal(fixed.steps[first + 1].kind, "hands_on");
  assert.equal(new Set(fixed.steps.map((s) => s.id)).size, fixed.steps.length);
  const added = addStep(doc, "verify");
  assert.equal(added.steps.at(-1)!.kind, "verify");
  assert.equal(moveStep(fixed, 0, -1), fixed);
  const moved = moveStep(fixed, 0, 1);
  assert.equal(moved.steps[1].id, fixed.steps[0].id);
  assert.equal(removeStep(fixed, 0).steps.length, fixed.steps.length - 1);
  assert.equal(doc.steps.length, DEMO_SOP_DRAFT.doc.steps.length);          // never mutates
});

test("issues pinned to steps, statuses and actions", () => {
  const x = { check: { ...DEMO_SOP_DRAFT.check, issues: [{ code: "hands_on_before_loto", message: "m", field: "steps[0]", blocking: true },
    { code: "bypasses_safety", message: "m", field: "steps[0].caution", blocking: true },
    { code: "no_ppe", message: "m", field: "ppe", blocking: true }] } };
  assert.deepEqual(stepIssues(x, 0).map((i) => i.code), ["hands_on_before_loto", "bypasses_safety"]);
  assert.deepEqual(stepIssues(x, 1), []);
  assert.deepEqual(statusActions({ status: "draft", check: x.check }).map((a) => a.to), ["in_review"]);
  assert.deepEqual(statusActions({ status: "in_review", check: x.check }).map((a) => a.to), ["approved", "draft"]);
  assert.equal(statusActions({ status: "approved", check: x.check })[0].needsReason, true);
});

test("list filters and counts", () => {
  const items = [DEMO_SOP_APPROVED, DEMO_OPL_APPROVED, DEMO_SOP_DRAFT];
  assert.equal(filterSops(items, { kind: "opl", status: "all", q: "" }).length, 1);
  assert.equal(filterSops(items, { kind: "all", status: "draft", q: "" })[0].id, DEMO_SOP_DRAFT.id);
  assert.equal(filterSops(items, { kind: "all", status: "all", q: "e-415" }).length, 2);
  assert.deepEqual(countByStatus(items), { draft: 1, in_review: 0, approved: 2 });
  assert.equal(sopHref("line a", "x/1"), "/lines/line%20a/sops/x%2F1");
  assert.deepEqual(linesOf(" Gloves \n\n Glasses"), ["Gloves", "Glasses"]);
});

test("matrix helpers: people by shift, cells, gaps, groups", () => {
  const m = DEMO_MATRIX;
  const groups = peopleByShift(m);
  assert.deepEqual(groups.map((g) => g.shift), ["day", "night"]);
  assert.equal(groups[1].people.length, 2);
  const press = m.skills.find((s) => s.key === "machine:mach-press")!;
  const cy = m.people.find((p) => p.name === "Cy Patel")!;
  const cell = cellOf(m, cy.id, press.key)!;
  assert.equal(cell.level, 1);
  assert.equal(cell.proposed_level, 2);                                   // the sign-off proposes, never applies
  assert.equal(gapFor(m, press.key, "night")!.severity, "nobody");
  assert.ok(proposalCount(m) >= 1);
  const sg = skillGroups(m);
  assert.deepEqual(sg.map((g) => g.title), ["Filler PLC cell", "Cap press", "Palletizing robot"]);
  assert.equal(shortSkillName(press), "run, reset and fix");
  assert.equal(shiftLabel("night"), "Night");
  assert.equal(shiftLabel(""), "No shift");
});
