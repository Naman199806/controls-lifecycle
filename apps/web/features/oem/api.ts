/** OEM portal API calls (brief 100). OEM users call /oem/* with their own session (oem:read / oem:write scopes,
 *  no tenant); plant users call /oem-sharing and /lines/{id}/oem/*. Offline (no API configured): mock data. */
import { API_CONFIGURED, api } from "@/lib/api";
import { loadSession, saveSession } from "@/lib/session-state";
import {
  MOCK_INVITES, MOCK_ME, MOCK_ORG_ID, MOCK_PRODUCTS, MOCK_PUBLICATIONS, MOCK_SHARES, MOCK_STATS, mockLinePublications,
} from "./mock";
import type {
  FieldStats, Invite, InviteCreated, LinePublications, Membership, OemMe, OemRole, Product, Publication,
  PublicationBody, PublicationKind, PublicationPage, PublishResult, RefreshResult, Severity, Share, ShareChoice,
} from "./types";

const enc = encodeURIComponent;

// ---- OEM side ------------------------------------------------------------------------------------------------

export async function getOemMe(): Promise<OemMe> {
  if (!API_CONFIGURED) return MOCK_ME;
  return api.get<OemMe>("/oem/me");
}

export async function redeemInvite(code: string): Promise<Membership> {
  if (!API_CONFIGURED) return MOCK_ME.orgs[0];
  return api.post<Membership>("/oem/invites/redeem", { body: { code: code.trim() } });
}

export async function listProducts(orgId: string): Promise<Product[]> {
  if (!API_CONFIGURED) return MOCK_PRODUCTS;
  return (await api.get<{ items: Product[] }>(`/oem/orgs/${enc(orgId)}/products`)).items;
}

export async function createProduct(orgId: string, p: { model: string; family?: string; category?: string }): Promise<Product> {
  if (!API_CONFIGURED) return { id: `mock-${p.model}`, model: p.model, family: p.family ?? null, category: p.category ?? null, created_at: new Date().toISOString() };
  return api.post<Product>(`/oem/orgs/${enc(orgId)}/products`, { body: p });
}

export async function listPublications(orgId: string, q: { kind?: PublicationKind; product_id?: string } = {}): Promise<PublicationPage> {
  if (!API_CONFIGURED) {
    const items = MOCK_PUBLICATIONS.filter((p) => (!q.kind || p.kind === q.kind) && (!q.product_id || p.product_id === q.product_id));
    return { items, next_cursor: null };
  }
  return api.get<PublicationPage>(`/oem/orgs/${enc(orgId)}/publications`, { query: { ...q, limit: 200 } });
}

const PUB_KEY = "racklore.mock.oem-publications.v1";

export async function getPublication(id: string): Promise<Publication> {
  if (!API_CONFIGURED) return [...(loadSession<Publication[]>(PUB_KEY) ?? []), ...MOCK_PUBLICATIONS].find((p) => p.id === id) ?? MOCK_PUBLICATIONS[0];
  return api.get<Publication>(`/oem/publications/${enc(id)}`);
}

export interface NewPublication {
  product_id: string; kind: PublicationKind; title: string; severity?: Severity | null; body: PublicationBody; notes?: string;
}

export async function createPublication(orgId: string, p: NewPublication): Promise<Publication> {
  if (!API_CONFIGURED) {
    const product = MOCK_PRODUCTS.find((x) => x.id === p.product_id) ?? MOCK_PRODUCTS[0];
    const made: Publication = { ...MOCK_PUBLICATIONS[0], id: `mock-new-${Date.now().toString(36)}`, product_id: product.id, model: product.model, kind: p.kind, title: p.title,
      severity: p.severity ?? null, status: "draft", published_at: null, body: p.body, current_version: 1,
      versions: [{ version: 1, body: p.body, notes: p.notes ?? null, created_at: new Date().toISOString() }] };
    saveSession(PUB_KEY, [made, ...(loadSession<Publication[]>(PUB_KEY) ?? [])].slice(0, 20));
    return made;
  }
  return api.post<Publication>(`/oem/orgs/${enc(orgId)}/publications`, { body: { ...p, severity: p.severity ?? null } });
}

export async function addVersion(id: string, body: PublicationBody, notes?: string): Promise<Publication> {
  if (!API_CONFIGURED) {
    const p = await getPublication(id);
    const v = p.current_version + 1;
    return { ...p, body, current_version: v, versions: [{ version: v, body, notes: notes ?? null, created_at: new Date().toISOString() }, ...p.versions] };
  }
  return api.post<Publication>(`/oem/publications/${enc(id)}/versions`, { body: { body, notes: notes || null } });
}

export async function publishPublication(id: string): Promise<PublishResult> {
  if (!API_CONFIGURED) {
    const p = await getPublication(id);
    return { publication: { ...p, status: "published", published_at: new Date().toISOString() },
      reach: p.kind === "service_bulletin" ? { k: 3, plants: 14, fewer_than_k: false } : null };
  }
  return api.post<PublishResult>(`/oem/publications/${enc(id)}/publish`);
}

export async function withdrawPublication(id: string): Promise<Publication> {
  if (!API_CONFIGURED) return { ...(await getPublication(id)), status: "withdrawn" };
  return api.post<Publication>(`/oem/publications/${enc(id)}/withdraw`);
}

export async function getFieldStats(orgId: string, productId?: string): Promise<FieldStats> {
  if (!API_CONFIGURED) return productId ? { ...MOCK_STATS, items: MOCK_STATS.items.filter((s) => s.product_id === productId) } : MOCK_STATS;
  return api.get<FieldStats>(`/oem/orgs/${enc(orgId)}/field-stats`, { query: productId ? { product_id: productId } : {} });
}

export async function refreshFieldStats(orgId: string, windowDays = 365): Promise<RefreshResult> {
  if (!API_CONFIGURED) return { k: 3, written: MOCK_STATS.items.length, suppressed: 6, enough_plants: true, window_days: windowDays };
  return api.post<RefreshResult>(`/oem/orgs/${enc(orgId)}/field-stats/refresh`, { body: { window_days: windowDays } });
}

export async function listInvites(orgId: string): Promise<Invite[]> {
  if (!API_CONFIGURED) return MOCK_INVITES;
  return (await api.get<{ items: Invite[] }>(`/oem/orgs/${enc(orgId)}/invites`)).items;
}

export async function createInvite(orgId: string, role: OemRole, label: string): Promise<InviteCreated> {
  if (!API_CONFIGURED) return { invite: { ...MOCK_INVITES[1], role, label }, code: "oem_MockCodeShownOnceOnly_0123456789", signup_path: "/oem/join" };
  return api.post<InviteCreated>(`/oem/orgs/${enc(orgId)}/invites`, { body: { role, label: label || null } });
}

export { MOCK_ORG_ID };

// ---- plant side ----------------------------------------------------------------------------------------------

export async function listShares(): Promise<Share[]> {
  if (!API_CONFIGURED) return MOCK_SHARES;
  return (await api.get<{ items: Share[] }>("/oem-sharing")).items;
}

export async function setShare(orgId: string, choice: ShareChoice): Promise<Share> {
  if (!API_CONFIGURED) {
    const s = MOCK_SHARES.find((x) => x.oem_org_id === orgId) ?? MOCK_SHARES[0];
    const any = Object.values(choice).some(Boolean);
    return { ...s, ...choice, opted_in: any, revoked_at: any ? null : new Date().toISOString() };
  }
  return api.put<Share>(`/oem-sharing/${enc(orgId)}`, { body: choice });
}

export async function revokeShare(orgId: string): Promise<Share> {
  if (!API_CONFIGURED) return setShare(orgId, { fault_counts: false, part_failures: false, mtbf: false, fixes: false });
  return api.delete<Share>(`/oem-sharing/${enc(orgId)}`);
}

export async function lineOemPublications(lineId: string, kind?: PublicationKind): Promise<LinePublications> {
  if (!API_CONFIGURED) {
    const all = mockLinePublications(lineId);
    return kind ? { ...all, items: all.items.filter((i) => i.publication.kind === kind) } : all;
  }
  return api.get<LinePublications>(`/lines/${enc(lineId)}/oem/publications`, { query: kind ? { kind } : {} });
}
