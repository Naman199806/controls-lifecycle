import assert from "node:assert/strict";
import { test } from "node:test";
import { buildInviteLink, firstLanding, inviteStatus, MAX_INVITES_AT_ONCE, parseEmails, parseInvitePreset, upsertInvite, type InviteRecord } from "./invite-logic";

test("a pasted list: commas, lines, 'Name <email>', duplicates and bad entries", () => {
  const r = parseEmails("Ana Ruiz <ana@x.com>, bo@x.com;\nANA@x.com\nnot-an-email  cy@x.org");
  assert.deepEqual(r.valid, ["ana@x.com", "bo@x.com", "cy@x.org"]);
  assert.deepEqual(r.invalid, ["not-an-email"]);
});

test("a very long list is capped and says by how much", () => {
  const text = Array.from({ length: MAX_INVITES_AT_ONCE + 3 }, (_, i) => `u${i}@x.com`).join("\n");
  const r = parseEmails(text);
  assert.equal(r.valid.length, MAX_INVITES_AT_ONCE);
  assert.equal(r.tooMany, 3);
});

test("the link carries role and lines, and reads back", () => {
  const link = buildInviteLink("https://app.example/", "tok 1", { persona: "maintenance", lineIds: ["l1", "l2"], by: "Dana", company: "Acme", companyId: "c1" });
  const u = new URL(link);
  assert.equal(u.pathname, "/invite/tok%201");
  const p = parseInvitePreset((k) => u.searchParams.get(k));
  assert.deepEqual(p, { persona: "maintenance", lineIds: ["l1", "l2"], by: "Dana", company: "Acme", companyId: "c1" });
});

test("a tampered or empty preset falls back safely", () => {
  const p = parseInvitePreset((k) => ({ r: "root", l: "ok-1,<script>,x y" } as Record<string, string>)[k] ?? null);
  assert.equal(p.persona, "engineer");
  assert.deepEqual(p.lineIds, ["ok-1"]);
});

test("each role lands on its own Home", () => {
  assert.equal(firstLanding("manager", ["l1"]), "/");
  assert.equal(firstLanding("maintenance", ["l1"]), "/my-work");
  assert.equal(firstLanding("engineer", ["l1"]), "/lines/l1");
});

test("a job travels in the link, sets the workspace, and an operator lands on Home", () => {
  const link = buildInviteLink("https://app.example", "t", { persona: "maintenance", job: "operator", lineIds: ["l1"], by: "", company: "", companyId: "c1" });
  const p = parseInvitePreset((k) => new URL(link).searchParams.get(k));
  assert.equal(p.job, "operator");
  assert.equal(p.persona, "maintenance");
  assert.equal(firstLanding(p.persona, p.lineIds, p.job), "/");
  assert.equal(parseInvitePreset((k) => (k === "j" ? "boss" : null)).job, undefined);
});

test("status: invited, expired, joined, active in the last 7 days", () => {
  const now = Date.parse("2026-12-13T00:00:00Z");
  assert.equal(inviteStatus({ expiresAt: "2026-12-20T00:00:00Z", joined: false }, now), "invited");
  assert.equal(inviteStatus({ expiresAt: "2026-12-01T00:00:00Z", joined: false }, now), "expired");
  assert.equal(inviteStatus({ joined: true }, now), "joined");
  assert.equal(inviteStatus({ joined: true, lastActiveAt: "2026-12-10T00:00:00Z" }, now), "active");
  assert.equal(inviteStatus({ joined: true, lastActiveAt: "2026-12-01T00:00:00Z" }, now), "joined");
});

test("resending replaces the earlier invite for the same email", () => {
  const rec = (token: string): InviteRecord => ({ id: token, email: "A@x.com", persona: "manager", lineIds: [], token, link: "", createdAt: "", expiresAt: "" });
  const list = upsertInvite(upsertInvite([], rec("t1")), { ...rec("t2"), email: "a@x.com" });
  assert.equal(list.length, 1);
  assert.equal(list[0].token, "t2");
});

test("the link also names the plant and the lines, so they show before joining (brief 385)", () => {
  const link = buildInviteLink("https://app.example", "t", { persona: "maintenance", lineIds: ["l1"], by: "Dana", company: "Acme", companyId: "c1", plant: "Akron", lineNames: ["Filler, line 1"] });
  const q = new URL(link).searchParams;
  const p = parseInvitePreset((k) => q.get(k), (k) => q.getAll(k));
  assert.equal(p.plant, "Akron");
  assert.deepEqual(p.lineNames, ["Filler, line 1"]);
});
