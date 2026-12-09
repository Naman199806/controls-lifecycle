import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ROLE_LABEL, accessLabel, addErrors, daysLeft, offlineLineMain, orderSources, roleHelp, sortMembers, sourceBadge,
} from "./logic";
import * as M from "./mock";
import type { LineMember, LineMainSource } from "./types";

const mem = (over: Partial<LineMember>): LineMember => ({
  id: "m", line_id: "l", user_id: "u", role: "viewer", display_name: "X", until: null, active: true, expired: false,
  created_at: "2026-12-01T00:00:00Z", ...over,
});

test("days left counts calendar days, today included", () => {
  assert.equal(daysLeft("2026-12-08", "2026-12-08"), 0);
  assert.equal(daysLeft("2026-12-11", "2026-12-08"), 3);
  assert.equal(daysLeft("2026-12-07", "2026-12-08"), -1);
  assert.equal(daysLeft(null, "2026-12-08"), null);
});

test("access label says when a contractor's access ends, in words", () => {
  const t = "2026-12-08";
  assert.equal(accessLabel(mem({ role: "engineer" }), t).text, "No end date");
  assert.equal(accessLabel(mem({ role: "contractor", until: "2026-12-08" }), t).text, "Ends today");
  assert.equal(accessLabel(mem({ role: "contractor", until: "2026-12-09" }), t).text, "Ends tomorrow");
  assert.equal(accessLabel(mem({ role: "contractor", until: "2026-12-20" }), t).text, "Ends in 12 days (2026-12-20)");
  const gone = accessLabel(mem({ role: "contractor", until: "2026-12-06", expired: true, active: false }), t);
  assert.equal(gone.text, "Access ended 2 days ago (2026-12-06)");
  assert.equal(gone.tone, "danger");
  assert.equal(accessLabel(mem({ role: "contractor", until: "2026-12-10" }), t).tone, "warn");
  assert.equal(accessLabel(mem({ role: "contractor", until: "2027-02-01" }), t).tone, "neutral");
});

test("a contractor needs an end date that is not in the past", () => {
  const t = "2026-12-08";
  assert.deepEqual(addErrors({ user_id: "u", role: "contractor", display_name: "Cory", until: null }, t), ["A contractor needs an end date."]);
  assert.deepEqual(addErrors({ user_id: "u", role: "contractor", display_name: "Cory", until: "2026-12-07" }, t), ["The end date can not be in the past."]);
  assert.deepEqual(addErrors({ user_id: "u", role: "contractor", display_name: "Cory", until: "2026-12-08" }, t), []);
  assert.deepEqual(addErrors({ user_id: "", role: "viewer", display_name: " ", until: null }, t), ["Pick a person.", "A name is required."]);
  assert.deepEqual(addErrors({ user_id: "u", role: "engineer", display_name: "Erin", until: null }, t), []);
});

test("members sort expired last, then contractors by end date, then by name", () => {
  const list = [
    mem({ id: "1", display_name: "Zed" }),
    mem({ id: "2", display_name: "Cory", role: "contractor", until: "2026-12-20" }),
    mem({ id: "3", display_name: "Old", role: "contractor", until: "2026-12-01", expired: true, active: false }),
    mem({ id: "4", display_name: "Amy", role: "owner" }),
    mem({ id: "5", display_name: "Bo", role: "contractor", until: "2026-12-10" }),
  ];
  assert.deepEqual(sortMembers(list).map((m) => m.id), ["4", "1", "5", "2", "3"]);
});

test("every role has a label and a plain-words help line", () => {
  for (const r of Object.keys(ROLE_LABEL) as (keyof typeof ROLE_LABEL)[]) assert.ok(roleHelp(r).length > 10);
  assert.match(roleHelp("contractor"), /end date/);
});

const src = (label: "line main" | "draft", title: string): LineMainSource =>
  ({ label, title, text: "t", kind: "troubleshooting", revision: label === "draft" ? null : "A", library_item_id: null, workspace_item_id: null });

test("line main is always listed before a draft, and a draft is badged as yours only", () => {
  const got = orderSources([src("draft", "My idea"), src("line main", "Official"), src("line main", "Second")]);
  assert.deepEqual(got.map((s) => s.title), ["Official", "Second", "My idea"]);
  assert.equal(sourceBadge(src("draft", "x")).text, "Draft · only you");
  assert.equal(sourceBadge(src("line main", "x")).text, "Line main · rev A");
});

test("a saved card from before line main existed shows nothing instead of failing", () => {
  assert.deepEqual(offlineLineMain({}), []);
  assert.deepEqual(offlineLineMain({ line_main: undefined }), []);
  assert.equal(offlineLineMain({ line_main: [src("draft", "d"), src("line main", "m")] })[0].title, "m");
});

test("mock: contractor reads until the end date, then not", () => {
  M.resetMock();
  const t = M.mockToday();
  assert.equal(M.mockMyAccess("line-3", "u-cory", t).can_read, true);
  assert.equal(M.mockMyAccess("line-3", "u-cory", M.addDays(t, 40)).can_read, false);
  assert.equal(M.mockMyAccess("line-3", "u-cory", M.addDays(t, 40)).expired, true);
});

test("mock: turning the setting off hides line main from people not on the line", () => {
  M.resetMock();
  const t = M.mockToday();
  assert.equal(M.mockMyAccess("line-3", "u-tom-x", t).can_read, true);
  M.mockSetAccess(false);
  assert.equal(M.mockMyAccess("line-3", "u-tom-x", t).can_read, false);
  assert.equal(M.mockMyAccess("line-3", "u-olga", t).can_read, true);
  M.mockSetAccess(true);
});

test("floor app keeps line main with the saved card and drops it when the fresh card has none", async () => {
  const { cacheCard, cachedCard } = await import("../floor/idb");
  const card = (line_main: LineMainSource[]) => ({
    machine: { id: "mach-1", name: "Capper", line_id: "l", line_name: "Line 3", plant_id: "p", plant_name: "Plant" },
    open_faults: [], fixes: [], spares: [], sops: [], recent_logs: [], line_main, fetched_at: "2026-12-08T09:00:00Z",
  });
  await cacheCard(card([src("draft", "Mine"), src("line main", "Official")]));
  const saved = await cachedCard("mach-1");
  assert.deepEqual(offlineLineMain(saved!.card).map((s) => s.title), ["Official", "Mine"]);   // offline: main first
  await cacheCard(card([]));                                                                   // access ended: refresh clears it
  assert.deepEqual(offlineLineMain((await cachedCard("mach-1"))!.card), []);
});
