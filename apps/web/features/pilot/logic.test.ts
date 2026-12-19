import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { approvedSnapshots, computeScorecard, emptySignOff, record, SignOffError, verifyAudit } from "./logic";
import type { ScorecardIn } from "./types";

const vectors = JSON.parse(readFileSync(new URL("./scorecard-vectors.json", import.meta.url), "utf8")) as Array<{ inputs: ScorecardIn; expected: ReturnType<typeof computeScorecard> }>;

test("the web mirror matches the Python rule on every golden vector, except the offline digest", () => {
  assert.ok(vectors.length >= 5);
  for (const v of vectors) {
    const got = computeScorecard(v.inputs);
    const strip = (s: typeof got) => ({ ...s, locked_at: s.locked_at.slice(0, 19), lines: s.lines.map((l) => ({ ...l, digest: "" })) });
    const want = { ...v.expected, locked_at: v.expected.locked_at.slice(0, 19), lines: v.expected.lines.map((l) => ({ ...l, digest: "" })) };
    assert.deepEqual(strip(got), want);
  }
});

const ok = () => computeScorecard(vectors[0].inputs).lines[0];

test("approve locks, trail verifies, forged trail does not", () => {
  const c = ok();
  let s = record(emptySignOff(), c, "comment", { by: "Jo", role: "Plant manager", at: "2027-03-15T08:00:00Z", comment: "Matches our log" });
  s = record(s, c, "approve", { by: "Jo", role: "Plant manager", at: "2027-03-15T08:01:00Z", seenDigest: c.digest });
  assert.equal(s.states[c.line_id], "approved");
  assert.equal(approvedSnapshots(s)[0].recovered_minutes, 270);
  assert.ok(verifyAudit(s.audit));
  assert.ok(!verifyAudit([{ ...s.audit[0], by: "Someone else" }, s.audit[1]]));
  assert.throws(() => record(s, c, "dispute", { by: "Jo", role: "PM", at: "x", comment: "no" }), (e: unknown) => e instanceof SignOffError && e.code === "SIGNOFF_LOCKED");
});

test("refusals carry the same codes as the rule", () => {
  const c = ok();
  const code = (f: () => unknown) => { try { f(); } catch (e) { return (e as SignOffError).code; } return "none"; };
  assert.equal(code(() => record(emptySignOff(), c, "approve", { by: "Jo", role: "PM", at: "x", seenDigest: "old" })), "SIGNOFF_STALE");
  assert.equal(code(() => record(emptySignOff(), c, "dispute", { by: "Jo", role: "PM", at: "x" })), "SIGNOFF_DISPUTE_NEEDS_COMMENT");
  assert.equal(code(() => record(emptySignOff(), c, "comment", { by: " ", role: "PM", at: "x", comment: "c" })), "SIGNOFF_WHO");
  const late = computeScorecard(vectors[2].inputs).lines[0];
  assert.equal(code(() => record(emptySignOff(), late, "approve", { by: "Jo", role: "PM", at: "x", seenDigest: late.digest })), "SIGNOFF_NOT_READY");
});

test("flagged weeks stay out of the headline", () => {
  const b = computeScorecard(vectors[1].inputs).lines[0];
  assert.ok(b.flagged_weeks >= 1);
  assert.ok((b.recovered_minutes ?? 0) < (b.recovered_minutes_all_weeks ?? 0));
});
