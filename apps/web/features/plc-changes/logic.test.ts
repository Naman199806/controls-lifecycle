import { test } from "node:test";
import assert from "node:assert/strict";
import {
  changeHref, countsLine, dailyCounts, diffTitle, fieldLabel, groupRungs, noiseLine, pct, rateText, sortTags, uploadProblem,
  versionNumbers,
} from "./logic";
import { mockDiff, mockSummary, mockTimeline, mockVersions, scenarioFrom } from "./mock";
import type { FaultRate, TagChange } from "./types";

const M = "0190d0a8-6a1e-7c2b-9a3e-000000000097";

test("timeline positions are clamped percentages", () => {
  const s = "2026-12-01T00:00:00Z", e = "2026-12-11T00:00:00Z";
  assert.equal(pct("2026-12-06T00:00:00Z", s, e), 50);
  assert.equal(pct("2026-11-01T00:00:00Z", s, e), 0);
  assert.equal(pct("2027-01-01T00:00:00Z", s, e), 100);
  assert.equal(pct("2026-12-06T00:00:00Z", e, s), 0);
});

test("versions are numbered oldest first, per machine", () => {
  const n = versionNumbers([
    { id: "b", machine_id: "m1", imported_at: "2026-12-02T00:00:00Z" },
    { id: "a", machine_id: "m1", imported_at: "2026-12-01T00:00:00Z" },
    { id: "c", machine_id: "m2", imported_at: "2026-11-01T00:00:00Z" },
    { id: "b", machine_id: "m1", imported_at: "2026-12-02T00:00:00Z" },
  ]);
  assert.deepEqual([n.get("a"), n.get("b"), n.get("c")], [1, 2, 1]);
});

test("counts, noise and fault-rate lines", () => {
  assert.equal(countsLine({ rungs_changed: 3, rungs_added: 2, rungs_removed: 1, tags_changed: 4, io_changed: 3, alarm_bits_changed: 1 }),
    "3 rungs changed · 2 added · 1 removed · 4 tags · 3 I/O · 1 alarm bit");
  assert.equal(countsLine({ rungs_changed: 0 }), "No logic, tag or I/O changes");
  assert.equal(countsLine(null), "Not compared yet");
  assert.equal(noiseLine({ comment_only: 2, reordered: 1, runtime_values: 1 }),
    "Hidden as noise: 2 comment-only edits, 1 reordered rung, 1 runtime value.");
  assert.equal(noiseLine({}), null);
  const r: FaultRate = { status: "rose", window_hours: 168, before_count: 1, after_count: 5, before_minutes: 8, after_minutes: 60,
    new_codes: [], message: "", rule: "PLC-CHANGE-FR-1" };
  assert.equal(rateText(r), "1 stop before, 5 after (7 days each side)");
  assert.equal(rateText({ ...r, window_hours: 26 }), "1 stop before, 5 after (26 h each side)");
});

test("rungs group by program and routine; important tags first", () => {
  const d = mockDiff(M);
  const groups = groupRungs(d.rungs);
  assert.deepEqual(groups.map((g) => g.key), ["MainProgram / Faults", "MainProgram / Hmi", "MainProgram / Diag"]);
  assert.ok(d.rungs.every((r) => !r.noise));
  assert.ok(mockDiff(M, true).rungs.some((r) => r.change === "moved"));
  const tags = sortTags(d.tags);
  assert.equal(tags[0].category, "preset");
  assert.equal(fieldLabel(tags[0]), ".PRE");
  assert.equal(fieldLabel({ field: "tag", change: "added" } as TagChange), "New tag");
});

test("stops per day", () => {
  const counts = dailyCounts([{ started_at: "2026-12-01T05:00:00Z" }, { started_at: "2026-12-01T23:00:00Z" },
    { started_at: "2026-12-03T01:00:00Z" }, { started_at: "2026-12-09T01:00:00Z" }], "2026-12-01T00:00:00Z", "2026-12-04T00:00:00Z");
  assert.deepEqual(counts, [2, 0, 1]);
});

test("upload checks, links and titles", () => {
  assert.equal(uploadProblem(null), "Choose an L5X export first.");
  assert.match(uploadProblem({ name: "line.ACD", size: 10 }) ?? "", /L5X/);
  assert.match(uploadProblem({ name: "big.L5X", size: 31 * 1024 * 1024 }) ?? "", /30 MB/);
  assert.equal(uploadProblem({ name: "Capper.l5x", size: 10 }), null);
  assert.equal(changeHref("m 1", "c"), "/machines/m%201/changes?change=c");
  const d = mockDiff(M);
  assert.equal(diffTitle(d, versionNumbers(mockVersions(M))), "v1 → v2");
});

test("mock timeline flags the version after which stops rose, and every scenario is safe", () => {
  const t = mockTimeline(M, "Capper 1");
  assert.equal(t.flagged.length, 1);
  assert.equal(t.versions.find((v) => v.id === t.flagged[0])?.fault_rate?.after_count, 5);
  assert.equal(mockTimeline(M, "Capper 1", "empty").events.length, 0);
  assert.equal(mockTimeline(M, "Capper 1", "data", "line").machines.length, 2);
  assert.equal(mockVersions(M, "one").length, 1);
  assert.equal(scenarioFrom("nope"), "data");
  assert.equal(scenarioFrom("empty"), "empty");
  const s = mockSummary("c");
  assert.equal(s.label, "AI summary · needs review");
  assert.ok(s.citations.every((c) => c.startsWith("MainProgram/")));
  assert.ok(!/online|revert|force/i.test(s.summary));
});
