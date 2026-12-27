import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  NO_BACKUP, NO_OWNER, diffSummary, getOffline, groupOwned, handoverSummary, isAway, lineDiff, putOffline,
  personOf, readOfflineStore, routingLine, safetyWords, stewardErrors, stewardWarnings, whenLabel,
} from "./logic";
import * as M from "./mock";

test("line diff keeps context and pairs a changed line", () => {
  assert.deepEqual(lineDiff("1. a\n2. b\n3. c", "1. a\n2. B\n3. c\n4. d"), [
    { op: " ", text: "1. a" }, { op: "-", text: "2. b" }, { op: "+", text: "2. B" }, { op: " ", text: "3. c" },
    { op: "+", text: "4. d" }]);
  assert.deepEqual(lineDiff(null, "x"), [{ op: "+", text: "x" }]);
  assert.equal(diffSummary({ items: 1, new: 1, added: 3, removed: 0 }), "1 item · 1 new · +3 −0 lines");
});

test("safety words mirror the server rule (whole words only)", () => {
  assert.deepEqual(safetyWords("sop", "Changeover", "Apply LOTO, then open the guard door"), ["loto", "guard"]);
  assert.deepEqual(safetyWords("sop", "Guardian grease", "Use the blue tub"), []);
  assert.deepEqual(safetyWords("loto", "Capper", ""), ["kind:loto"]);
});

test("steward warnings, errors and away dates", () => {
  assert.deepEqual(stewardWarnings([{ role: "owner" }]), [NO_BACKUP]);
  assert.deepEqual(stewardWarnings([]), [NO_OWNER, NO_BACKUP]);
  const s = (user_id: string, role: "owner" | "backup", from: string | null = null, until: string | null = null) =>
    ({ user_id, role, display_name: user_id, safety_reviewer: false, away_from: from, away_until: until });
  assert.deepEqual(stewardErrors([s("a", "owner"), s("b", "owner")]), ["A line has one owner."]);
  assert.deepEqual(stewardErrors([s("a", "owner", "2026-12-09", "2026-12-01")]), ["a: away until is before away from."]);
  assert.equal(isAway(s("a", "owner", "2026-12-07", "2026-12-20"), "2026-12-20"), true);
  assert.equal(isAway(s("a", "owner", "2026-12-07", "2026-12-20"), "2026-12-21"), false);
  assert.equal(whenLabel("2026-12-09T02:00:00Z"), "Dec 9, 02:00 UTC");
});

test("offline copy keeps the newest of each item, bounded", () => {
  let l = putOffline([], "a", 1, "t1");
  l = putOffline(l, "b", 2, "t2");
  l = putOffline(l, "a", 3, "t3");
  assert.deepEqual(l.map((e) => [e.key, e.value]), [["a", 3], ["b", 2]]);
  assert.equal(getOffline(l, "b")?.value, 2);
  assert.deepEqual(readOfflineStore("not json"), []);
  assert.equal(readOfflineStore(JSON.stringify(l)).length, 2);
});

test("handover summary and owned groups", () => {
  assert.equal(handoverSummary({ workspace_items: ["1", "2"], change_requests: ["c"] }),
    "Moved 2 drafts, 1 open change request. Nothing was deleted.");
  assert.equal(handoverSummary({}), "Nothing to move. Nothing was deleted.");
  assert.deepEqual(groupOwned([{ kind: "stewardship", id: "s", title: "owner", line_id: "l", detail: null }]).map((g) => g.label),
    ["Stewardships"]);
});

test("mock flow: draft -> publish -> backup approves while the owner is away -> main -> handover", () => {
  M.resetLineHubMock();
  M.setMockViewer("u-erin");
  const w = M.mockCreateItem({ kind: "troubleshooting", title: "Capper jam E21", body: "1. Clear the cap.\n2. Reset E21.",
    line_id: "line-a1", visibility: "private", shared_with: [] });
  M.setMockViewer("u-tom");
  assert.throws(() => M.mockItem(w.id));                                         // private
  M.setMockViewer("u-erin");
  const cr = M.mockOpenCr("line-a1", [w.id], "E21 guide", "Night shift asked", "Erin Walsh");
  assert.equal(routingLine(cr), "Waiting on Ben Okafor (covering while the owner is away).");
  assert.throws(() => M.mockReview(cr.id, "approve", null));                    // not your own
  M.setMockViewer("u-ben");
  assert.deepEqual(M.mockReviewQueue().map((c) => c.id), [cr.id]);
  const done = M.mockReview(cr.id, "approve", null);
  assert.equal(done.status, "merged");
  assert.equal(done.covering_for, "Olga Novak");
  M.setMockViewer("u-tom");
  assert.ok(M.mockMain("line-a1", "E21").some((m) => m.title === "Capper jam E21" && m.approver_name === "Ben Okafor"));
  assert.deepEqual(M.mockAnswerSources("line-a1", "E21").map((s) => s.label), ["line main"]);
  assert.throws(() => M.mockOwned("u-erin"));                                   // admins only
  M.setMockViewer("u-olga");
  assert.ok(M.mockOwned("u-erin").handover_required);
  const h = M.mockHandover("u-erin", "u-ben", "Ben Okafor");
  assert.ok(h.items_moved.workspace_items.includes(w.id));
  assert.equal(M.mockOwned("u-erin").handover_required, false);
});

test("mock safety content waits for the owner or a safety reviewer", () => {
  M.resetLineHubMock();
  M.setMockViewer("u-erin");
  const w = M.mockCreateItem({ kind: "sop", title: "Starwheel change", body: "Apply LOTO on the main disconnect.",
    line_id: "line-a1", visibility: "private", shared_with: [] });
  const cr = M.mockOpenCr("line-a1", [w.id], "SOP", "New part", "Erin");
  assert.equal(cr.safety, true);
  assert.equal(cr.routing?.state, "unrouted");                                   // owner away, backup not a safety reviewer
  M.setMockViewer("u-ben");
  assert.throws(() => M.mockReview(cr.id, "approve", null));
});

test("the steward warning text matches the rules module", () => {
  const src = readFileSync(new URL("../../../../packages/rules/src/rules/review_routing.py", import.meta.url), "utf8");
  assert.ok(src.includes(`NO_BACKUP = "${NO_BACKUP}"`));
  assert.ok(src.includes(`NO_OWNER = "${NO_OWNER}"`));
});

test("a company member is listed by name, then by email, never only by an id (brief 345)", () => {
  const m = { user_id: "0193a0b0-1111-7000-8000-000000000001", role: "member" };
  assert.equal(personOf({ ...m, name: "Sample Technician", email: "t@sample.example" }).name, "Sample Technician");
  assert.equal(personOf({ ...m, name: "  ", email: "t@sample.example" }).name, "t@sample.example");
  assert.deepEqual(personOf({ ...m, name: null }), { user_id: m.user_id, role: "member", name: "Member 0193a0b0" });
});
