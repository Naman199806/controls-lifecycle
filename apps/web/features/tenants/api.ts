/** Tenant, member and invite services. Offline they run on an in-memory mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { fetchAll } from "@/lib/api/paginate";
import type { InviteCreated, InviteIn, Member, Tenant } from "@/lib/types";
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

export async function acceptInvite(token: string): Promise<Tenant> {
  if (!API_CONFIGURED) return mockTenants.accept(mock(), token);
  return api.post<Tenant>(`/invites/${enc(token)}/accept`);
}
