import assert from "node:assert/strict";
import { test } from "node:test";
import { sampleReview } from "./mock";
import {
  actionTicket, barWidths, changedLabel, changedValue, compareText, neighbour, pct, points, signedMinutes, statusBadges,
  stepScreen, tone, typingTarget, validateAction,
} from "./logic";

const base = () => sampleReview("line-1");

test("percent and points wording", () => {
  assert.equal(pct(0.8734), "87.3%");
  assert.equal(pct(null), "n/a");
  assert.equal(points(1.25), "+1.3 pts");
  assert.equal(points(-3), "−3.0 pts");
  assert.equal(points(0.01), "0.0 pts");
  assert.equal(points(null), "n/a");
  assert.equal(signedMinutes(12), "+12 min");
  assert.equal(signedMinutes(-5), "−5 min");
  assert.equal(signedMinutes(0), "0 min");
});

test("tone: within half a point is flat", () => {
  assert.equal(tone(0.4), "neutral");
  assert.equal(tone(2), "success");
  assert.equal(tone(-2), "danger");
  assert.equal(tone(null), "neutral");
});

test("compare text names last week and the average, or says there is nothing", () => {
  const k = base().report.kpis[0];
  assert.match(compareText(k), /vs last week/);
  assert.match(compareText(k), /4-week average/);
  assert.equal(compareText({ ...k, vs_last_points: null, vs_avg_points: null }), "No earlier weeks to compare with");
  assert.match(compareText({ ...k, vs_avg_points: null }), /no 4-week average yet/);
});

test("badges: sample, not yet trusted, frozen or live", () => {
  const r = base();
  const keys = statusBadges(r).map((b) => b.key);
  assert.ok(keys.includes("sample") && keys.includes("untrusted"));
  const live = statusBadges({ ...r, source: "live", frozen_at: null, changed: [], in_progress: false });
  assert.ok(live.some((b) => b.key === "live"));
  const going = statusBadges({ ...r, source: "live", frozen_at: null, changed: [], in_progress: true });
  assert.ok(going.some((b) => b.key === "progress") && !going.some((b) => b.key === "live"));
  const trusted = statusBadges({ ...r, report: { ...r.report, sample: false, trust: { ...r.report.trust, state: "trusted", reasons: [] } } });
  assert.ok(trusted.some((b) => b.key === "trusted") && !trusted.some((b) => b.key === "sample"));
});

test("meeting keys move one screen, clamp at the ends and ignore other keys", () => {
  assert.equal(stepScreen(0, "ArrowRight", 7), 1);
  assert.equal(stepScreen(6, "ArrowRight", 7), 6);
  assert.equal(stepScreen(0, "ArrowLeft", 7), 0);
  assert.equal(stepScreen(3, "ArrowLeft", 7), 2);
  assert.equal(stepScreen(3, "PageDown", 7), 4);
  assert.equal(stepScreen(3, "Home", 7), 0);
  assert.equal(stepScreen(3, "End", 7), 6);
  assert.equal(stepScreen(3, "a", 7), null);
  assert.equal(stepScreen(3, "Enter", 7), null);
});

test("typing in a field is not navigation", () => {
  assert.equal(typingTarget({ tagName: "INPUT" }), true);
  assert.equal(typingTarget({ tagName: "TEXTAREA" }), true);
  assert.equal(typingTarget({ tagName: "DIV", isContentEditable: true }), true);
  assert.equal(typingTarget({ tagName: "BUTTON" }), false);
  assert.equal(typingTarget(null), false);
});

test("changed figures are named in plain words", () => {
  assert.equal(changedLabel("kpi.oee"), "OEE");
  assert.equal(changedLabel("kpi.availability"), "Availability");
  assert.equal(changedLabel("downtime.minutes"), "Unplanned downtime (min)");
  assert.equal(changedLabel("loss.E-STOP"), "Loss: E-STOP");
  assert.equal(changedLabel("fixes.week"), "Minutes recovered this week");
  assert.equal(changedLabel("tickets.Controls.overdue"), "Controls: tickets overdue");
  assert.equal(changedLabel("tickets.R&D.v2.opened"), "R&D.v2: tickets opened");
  assert.equal(changedValue("kpi.oee", 0.5), "50.0%");
  assert.equal(changedValue("downtime.minutes", 40), "40 min");
  assert.equal(changedValue("loss.JAM", null), "none");
  assert.equal(changedValue("projects.at_risk", 2), "2");
});

test("Pareto bars are relative to the biggest loss and never vanish", () => {
  assert.deepEqual(barWidths([{ minutes: 100 }, { minutes: 50 }, { minutes: 0.1 }]), [100, 50, 2]);
  assert.deepEqual(barWidths([{ minutes: 0 }]), [0]);
  assert.deepEqual(barWidths([]), []);
});

test("week neighbours: older and newer from a newest-first list", () => {
  const weeks = [{ monday: "2026-12-07" }, { monday: "2026-11-30" }, { monday: "2026-11-23" }];
  assert.equal(neighbour(weeks, "2026-11-30", -1), "2026-11-23");   // older
  assert.equal(neighbour(weeks, "2026-11-30", 1), "2026-12-07");    // newer
  assert.equal(neighbour(weeks, "2026-12-07", 1), null);
  assert.equal(neighbour(weeks, "2026-11-23", -1), null);
  assert.equal(neighbour(weeks, "2020-01-01", 1), null);
});

test("an action needs a title and an owner", () => {
  const owner = { id: "u1", name: "Ana" };
  assert.match(validateAction({ title: "", owner, due_on: "" }), /what has to happen/);
  assert.match(validateAction({ title: "Fix guard", owner: null, due_on: "" }), /owner/);
  assert.equal(validateAction({ title: "Fix guard", owner, due_on: "" }), "");
});

test("an action item becomes a follow-up ticket on the line, linked to the review", () => {
  const r = base();
  const t = actionTicket(r, { title: "  Replace infeed sensor ", owner: { id: "u1", name: "Ana" }, due_on: "2026-12-18", note: "Seen twice" });
  assert.equal(t.title, "Replace infeed sensor");
  assert.equal(t.kind, "follow_up");
  assert.equal(t.owner?.name, "Ana");
  assert.equal(t.line_id, "line-1");
  assert.equal(t.due_on, "2026-12-18");
  assert.match(t.description ?? "", /Seen twice/);
  assert.match(t.description ?? "", /Weekly line review 2026-W50 meeting/);
  assert.equal(t.source?.href, "/lines/line-1/review?week=2026-12-07");
  assert.equal(actionTicket(r, { title: "x", owner: null, due_on: "" }).due_on, null);
});

test("the sample review is honest about being a sample", () => {
  const r = base();
  assert.equal(r.report.sample, true);
  assert.equal(r.report.trust.state, "not_yet_trusted");
  assert.equal(r.report.trust.coverage.state, "coming_soon");
  assert.equal(r.report.losses.items.length, 5);
  assert.ok(r.report.kpis.every((k) => k.source.href.startsWith("/lines/")));
});
