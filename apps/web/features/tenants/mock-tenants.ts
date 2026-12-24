/** Offline tenants and members. The signed-in user is MOCK_USER_ID. */
import { ApiError } from "../../lib/api/client";
import type { InviteCreated, InviteIn, Tenant } from "../../lib/types";
import type { MemberProfile } from "./logic";

export const MOCK_USER_ID = "00000000-0000-7000-8000-00000000me01";

export type MockTenantDb = { tenants: Tenant[]; members: Record<string, MemberProfile[]>; invites: Record<string, string>; seq: number };

export function seedTenants(): MockTenantDb {
  return {
    tenants: [
      { id: "0193a000-0000-7000-8000-00000000acme", name: "Acme Plastics", role: "owner" },
      { id: "0193a000-0000-7000-8000-0000000north", name: "Northwind Foods", role: "admin" },
      // Brief 183: a company where the demo user is a plain member (no Data & setup, no Settings), for role specs.
      { id: "0193a000-0000-7000-8000-0000lakeside", name: "Lakeside Bottling", role: "member" },
    ],
    members: {
      "0193a000-0000-7000-8000-00000000acme": [
        { user_id: MOCK_USER_ID, role: "owner", email: "dana.whitfield@acme-plastics.example", name: "Dana Whitfield" },
        { user_id: "0193b000-0000-7000-8000-0000000000a2", role: "admin", email: "r.okafor@acme-plastics.example", name: "Ravi Okafor" },
        { user_id: "0193b000-0000-7000-8000-0000000000a3", role: "member", email: "maint.line3@acme-plastics.example", name: null },
      ],
      "0193a000-0000-7000-8000-0000000north": [
        { user_id: "0193b000-0000-7000-8000-0000000000n1", role: "owner", email: "j.lindqvist@northwind.example", name: "Jonas Lindqvist" },
        { user_id: MOCK_USER_ID, role: "admin", email: "dana.whitfield@acme-plastics.example", name: "Dana Whitfield" },
        { user_id: "0193b000-0000-7000-8000-0000000000n3", role: "member", email: "planner@northwind.example", name: "Mei Tanaka" },
      ],
      "0193a000-0000-7000-8000-0000lakeside": [
        { user_id: "0193b000-0000-7000-8000-0000000000l1", role: "owner", email: "owner@lakeside.example", name: "Sam Lake" },
        { user_id: MOCK_USER_ID, role: "member", email: "dana.whitfield@acme-plastics.example", name: "Dana Whitfield" },
      ],
    },
    invites: {},
    seq: 0,
  };
}

const roleIn = (db: MockTenantDb, tenantId: string, userId: string) => db.members[tenantId]?.find((m) => m.user_id === userId)?.role;

export const mockTenants = {
  myTenants: (db: MockTenantDb, userId = MOCK_USER_ID): Tenant[] =>
    db.tenants.filter((t) => db.members[t.id]?.some((m) => m.user_id === userId))
      .map((t) => ({ ...t, role: roleIn(db, t.id, userId)! })),
  create(db: MockTenantDb, name: string, userId = MOCK_USER_ID): Tenant {
    if (!name.trim()) throw new ApiError("VALIDATION_ERROR", "Company name is required", 422, null);
    const id = `0193a000-0000-7000-8000-${String(++db.seq).padStart(12, "0")}`;
    db.tenants.push({ id, name: name.trim(), role: "owner" });
    db.members[id] = [{ user_id: userId, role: "owner" }];
    return { id, name: name.trim(), role: "owner" };
  },
  members(db: MockTenantDb, tenantId: string): MemberProfile[] {
    const m = db.members[tenantId];
    if (!m) throw new ApiError("NOT_FOUND", "Tenant not found", 404, null);
    return m;
  },
  invite(db: MockTenantDb, tenantId: string, body: InviteIn, actor = MOCK_USER_ID): InviteCreated {
    const role = roleIn(db, tenantId, actor);
    if (role !== "owner" && role !== "admin") throw new ApiError("STORE_FORBIDDEN", "Only owners and admins can invite", 403, null);
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(body.email)) throw new ApiError("VALIDATION_ERROR", "Enter a valid email address", 422, null);
    const token = `inv_mock_${++db.seq}_${Math.random().toString(36).slice(2, 10)}`;
    db.invites[token] = tenantId;
    return { token, invite: { id: `inv-${db.seq}`, tenant_id: tenantId, email: body.email, role: body.role ?? "member", expires_at: new Date(Date.now() + 7 * 864e5).toISOString() } };
  },
  update(db: MockTenantDb, tenantId: string, userId: string, patch: { job?: MemberProfile["job"]; line_id?: string; name?: string }): void {
    const m = mockTenants.members(db, tenantId).find((x) => x.user_id === userId);
    if (!m) throw new ApiError("NOT_FOUND", "Member not found", 404, null);
    if (patch.job) m.job = patch.job;
    if (patch.line_id) m.line_id = patch.line_id;
    if (patch.name?.trim()) m.name = patch.name.trim();
  },
  remove(db: MockTenantDb, tenantId: string, userId: string, actor = MOCK_USER_ID): void {
    const list = mockTenants.members(db, tenantId);
    const target = list.find((m) => m.user_id === userId);
    if (!target) throw new ApiError("NOT_FOUND", "Member not found", 404, null);
    const role = roleIn(db, tenantId, actor);
    if (actor !== userId && role !== "owner" && role !== "admin") throw new ApiError("STORE_FORBIDDEN", "Only owners and admins can remove members", 403, null);
    if (target.role === "owner" && list.filter((m) => m.role === "owner").length <= 1) {
      throw new ApiError("STORE_LAST_OWNER", "Removing this member would leave the tenant without an owner", 409, null);
    }
    db.members[tenantId] = list.filter((m) => m.user_id !== userId);
  },
  accept(db: MockTenantDb, token: string, userId = MOCK_USER_ID): Tenant {
    const tenantId = db.invites[token];
    if (!tenantId) throw new ApiError("NOT_FOUND", "This invite link has expired. Ask for a new one", 404, null);
    delete db.invites[token];
    if (!roleIn(db, tenantId, userId)) db.members[tenantId].push({ user_id: userId, role: "member" });
    const t = db.tenants.find((x) => x.id === tenantId)!;
    return { ...t, role: roleIn(db, tenantId, userId)! };
  },
};
