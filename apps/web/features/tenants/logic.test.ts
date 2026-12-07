import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "../../lib/api/client";
import { canManageMembers, inviteLink, memberErrorMessage, needsOnboarding, pickActiveTenant, removeBlock } from "./logic";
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
  assert.equal(mockTenants.myTenants(db).length, 2);
  const t = mockTenants.create(db, "  Delta Mills ");
  assert.equal(t.name, "Delta Mills");
  assert.equal(t.role, "owner");
  assert.throws(() => mockTenants.remove(db, t.id, MOCK_USER_ID), (e: ApiError) => e.code === "STORE_LAST_OWNER");
  const inv = mockTenants.invite(db, acme.id, { email: "tech@example.com", role: "admin" });
  assert.equal(inv.invite.role, "admin");
  assert.throws(() => mockTenants.invite(db, acme.id, { email: "nope", role: "member" }), /valid email/);
  mockTenants.accept(db, inv.token, "new-user");
  assert.ok(db.members[acme.id].some((m) => m.user_id === "new-user"));
  assert.throws(() => mockTenants.accept(db, inv.token, "x"), /invalid or has expired/);
  mockTenants.remove(db, acme.id, "new-user");
  assert.ok(!db.members[acme.id].some((m) => m.user_id === "new-user"));
});
