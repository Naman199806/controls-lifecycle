/** Tenant, member and invite services. Offline they run on an in-memory mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { fetchAll } from "@/lib/api/paginate";
import type { Job } from "@/features/personas/jobs";
import { setMockJob } from "@/features/personas/api";
import type { InviteCreated, InviteIn, InviteOut, Member, Tenant } from "@/lib/types";
import { supabaseBrowser } from "@/lib/auth/browser-client";
import { AUTH_ENABLED } from "@/lib/auth/config";
import { withSelf } from "./logic";
import { mockTenants, seedTenants, type MockTenantDb } from "./mock-tenants";

let db: MockTenantDb | null = null;
const mock = () => (db ??= seedTenants());
const enc = encodeURIComponent;

export async function myTenants(): Promise<Tenant[]> {
  if (!API_CONFIGURED) return mockTenants.myTenants(mock());
  return (await api.get<{ items: Tenant[] }>("/tenants/me")).items;
}

export async function createTenant(name: string): Promise<Tenant> {
  if (!API_CONFIGURED) return mockTenants.create(mock(), name);
  return api.post<Tenant>("/tenants", { body: { name } });
}

export async function listMembers(tenantId: string): Promise<Member[]> {
  if (!API_CONFIGURED) return [...mockTenants.members(mock(), tenantId)];
  const members = await fetchAll<Member>(api.get, `/tenants/${enc(tenantId)}/members`);
  const sb = AUTH_ENABLED ? await supabaseBrowser() : null;
  return withSelf(members, (await sb?.auth.getSession())?.data.session?.user ?? null);
}

export async function inviteMember(tenantId: string, body: InviteIn): Promise<InviteCreated> {
  if (!API_CONFIGURED) return mockTenants.invite(mock(), tenantId, body);
  return api.post<InviteCreated>(`/tenants/${enc(tenantId)}/invites`, { body });
}

export async function removeMember(tenantId: string, userId: string): Promise<void> {
  if (!API_CONFIGURED) return mockTenants.remove(mock(), tenantId, userId);
  await api.delete(`/tenants/${enc(tenantId)}/members/${enc(userId)}`);
}

export async function acceptInvite(token: string, name?: string): Promise<Tenant> {
  if (!API_CONFIGURED) return mockTenants.accept(mock(), token);
  return api.post<Tenant>(`/invites/${enc(token)}/accept`, { body: { name: name?.trim() || null } });
}

/** Invites not yet accepted (owner/admin). Offline there is no server list: the browser's own record is used. */
export async function listInvites(tenantId: string): Promise<InviteOut[] | null> {
  if (!API_CONFIGURED) return null;
  return fetchAll<InviteOut>(api.get, `/tenants/${enc(tenantId)}/invites`);
}

export async function updateMember(tenantId: string, userId: string, patch: { job?: Job; line_id?: string; name?: string }): Promise<void> {
  if (!API_CONFIGURED) {
    mockTenants.update(mock(), tenantId, userId, patch);
    if (patch.job) setMockJob(userId, patch.job, patch.line_id ?? null);
    return;
  }
  await api.patch(`/tenants/${enc(tenantId)}/members/${enc(userId)}`, { body: patch });
}
