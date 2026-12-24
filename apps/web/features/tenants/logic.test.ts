import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "../../lib/api/client";
import { addPendingInvite, canManageMembers, expiresLabel, HANDOVER_PATH, inviteLink, isHandoverRequired, memberLabel, withSelf, memberErrorMessage, needsOnboarding, pickActiveTenant, removeBlock } from "./logic";
import { MOCK_USER_ID, mockTenants, seedTenants } from "./mock-tenants";

const [acme, north] = seedTenants().tenants;

test("the last owner cannot be removed; a second owner unblocks it", () => {
  const members = [{ user_id: "a", role: "owner" as const }, { user_id: "b", role: "member" as const }];
  assert.match(removeBlock(members, "a")!, /only owner/);
  assert.equal(removeBlock(members, "b"), null);
  assert.equal(removeBlock([...members, { user_id: "c", role: "owner" }], "a"), null);
});

test("server errors map to clear messages", () => {
  assert.match(memberErrorMessage(new ApiError("STORE_LAST_OWNER", "x", 409, null))!, /last owner/);
  assert.match(memberErrorMessage(new ApiError("STORE_FORBIDDEN", "x", 403, null))!, /owners and admins/);
  assert.equal(memberErrorMessage(new Error("x")), null);
});

test("roles, invite links and tenant choice", () => {
  assert.equal(canManageMembers("admin"), true);
  assert.equal(canManageMembers("member"), false);
  assert.equal(inviteLink("https://app.example/", "a b"), "https://app.example/invite/a%20b");
  assert.equal(pickActiveTenant([acme, north], north.id), north.id);
  assert.equal(pickActiveTenant([acme, north], "gone"), acme.id);
  assert.equal(pickActiveTenant([], "gone"), null);
});

test("onboarding gate: only when the user has no tenant, never on login/invite", () => {
  assert.equal(needsOnboarding([], "/plants"), true);
  assert.equal(needsOnboarding([], "/onboarding"), false);
  assert.equal(needsOnboarding([], "/invite/tok"), false);
  assert.equal(needsOnboarding([acme], "/plants"), false);
  assert.equal(needsOnboarding(null, "/plants"), false, "unknown (still loading or API-key mode) never redirects");
});

test("mock: create, invite, accept, remove with the last-owner guard", () => {
  const db = seedTenants();
  assert.equal(mockTenants.myTenants(db).length, 3);
  const t = mockTenants.create(db, "  Delta Mills ");
  assert.equal(t.name, "Delta Mills");
  assert.equal(t.role, "owner");
  assert.throws(() => mockTenants.remove(db, t.id, MOCK_USER_ID), (e: ApiError) => e.code === "STORE_LAST_OWNER");
  const inv = mockTenants.invite(db, acme.id, { email: "tech@example.com", role: "admin" });
  assert.equal(inv.invite.role, "admin");
  assert.throws(() => mockTenants.invite(db, acme.id, { email: "nope", role: "member" }), /valid email/);
  mockTenants.accept(db, inv.token, "new-user");
  assert.ok(db.members[acme.id].some((m) => m.user_id === "new-user"));
  assert.throws(() => mockTenants.accept(db, inv.token, "x"), /has expired/);
  mockTenants.remove(db, acme.id, "new-user");
  assert.ok(!db.members[acme.id].some((m) => m.user_id === "new-user"));
});

test("memberLabel prefers name and email, never a raw user id", () => {
  assert.deepEqual(memberLabel({ user_id: "u1", role: "member", email: "a@x.com", name: "Ana Ruiz" }), { primary: "Ana Ruiz", secondary: "a@x.com" });
  assert.deepEqual(memberLabel({ user_id: "u1", role: "member", email: "a@x.com" }), { primary: "a@x.com", secondary: null });
  assert.deepEqual(memberLabel({ user_id: "u1", role: "member", name: "  " }), { primary: "Name not set", secondary: null });
  assert.deepEqual(memberLabel({ user_id: "u1", role: "member" }), { primary: "Name not set", secondary: null });
});

test("mock members carry email and name for the Team screen", () => {
  const db = seedTenants();
  const list = mockTenants.members(db, acme.id) as Array<{ email?: string | null }>;
  assert.ok(list.every((m) => m.email && m.email.includes("@")));
});

test("pending invites: newest first, expired dropped", () => {
  const now = Date.parse("2026-12-07T12:00:00Z");
  const a = { email: "a@x.com", role: "member" as const, expires_at: "2026-12-10T00:00:00Z", link: "l1" };
  const b = { email: "b@x.com", role: "admin" as const, expires_at: "2026-12-12T00:00:00Z", link: "l2" };
  const old = { email: "c@x.com", role: "member" as const, expires_at: "2026-12-01T00:00:00Z", link: "l3" };
  assert.deepEqual(addPendingInvite([a, old], b, now).map((x) => x.email), ["b@x.com", "a@x.com"]);
  assert.deepEqual(addPendingInvite([a], { ...a, link: "l9" }, now).map((x) => x.link), ["l9"], "re-invite replaces");
  assert.equal(expiresLabel("2026-12-10T00:00:00Z", now), "Expires in 2 d");
  assert.equal(expiresLabel("2026-12-07T18:00:00Z", now), "Expires in 6 h");
});

test("removing a member who still owns line work says to hand it over, and links to the handover page", () => {
  const e = new ApiError("LINE_HUB_HANDOVER_REQUIRED", "member owns line work", 409, null);
  assert.equal(isHandoverRequired(e), true);
  assert.equal(isHandoverRequired(new ApiError("STORE_LAST_OWNER", "x", 409, null)), false);
  assert.equal(isHandoverRequired(new Error("x")), false);
  assert.match(memberErrorMessage(e)!, /hand .*over/i);
  assert.equal(HANDOVER_PATH, "/workspace/handover");
});

test("your own row carries your name and email, which the members API does not return (brief 325)", () => {
  const members = [{ user_id: "me", role: "owner" as const }, { user_id: "u2", role: "member" as const }];
  const out = withSelf(members, { id: "me", email: "sample.admin@sample-juice.example", user_metadata: { full_name: "Sample Admin" } });
  assert.deepEqual(memberLabel(out[0]), { primary: "Sample Admin", secondary: "sample.admin@sample-juice.example" });
  assert.equal(memberLabel(out[1]).primary, "Name not set");
  // Brief 330: what the API returned wins over the session.
  assert.equal(memberLabel(withSelf([{ user_id: "me", role: "owner" as const, name: "Given Name", email: "g@sample.test" }], { id: "me", email: "x@sample.test" })[0]).primary, "Given Name");
  assert.deepEqual(withSelf(members, null), members);
});
