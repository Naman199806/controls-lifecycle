/** Security settings API calls (brief 111): SSO and the audit export. Offline (no API configured) they run on synthetic
 *  mock data. Export, deletion and retention are features/admin-data (brief 303). */
import { API_CONFIGURED, ApiError, api } from "@/lib/api";
import { exportAuditCsv } from "@/features/compliance/api";
import { PUBLIC_MAIL_DOMAINS, normalizeDomain } from "./logic";
import type { SsoSettings, SsoSettingsIn } from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const PROVIDERS: SsoSettings["providers"] = [
  { id: "azure", name: "Microsoft Entra ID" }, { id: "google", name: "Google Workspace" },
];
const OWNER = "00000000-0000-4000-8000-00000000a001";

const hoursAgo = (h: number) => new Date(Date.now() - h * 3_600_000).toISOString();

let sso: SsoSettings;
let seeded = false;
/** Sample state, built on first use (never at import: no clock during prerender). */
function seed() {
  if (seeded) return;
  seeded = true;
  sso = {
    configured: true, provider: "azure", provider_name: "Microsoft Entra ID", domain: "acme-foods.example.com",
    enforced: false, updated_by: OWNER, updated_at: hoursAgo(50), providers: PROVIDERS, session_sso: true,
    session_email: "pat.owner@acme-foods.example.com",
  };
}

// ---- SSO -------------------------------------------------------------------------------------------

export async function getSso(): Promise<SsoSettings> {
  if (!API_CONFIGURED) { seed(); await pause(120); return { ...sso }; }
  return api.get<SsoSettings>("/settings/security/sso");
}

export async function putSso(body: SsoSettingsIn): Promise<SsoSettings> {
  if (!API_CONFIGURED) {
    seed();
    await pause(150);
    const domain = normalizeDomain(body.domain);
    if (PUBLIC_MAIL_DOMAINS.has(domain)) throw new ApiError("STORE_INVALID_INPUT", "a public mail domain cannot be used for single sign-on", 422, null);
    const name = PROVIDERS.find((p) => p.id === body.provider)?.name ?? body.provider;
    sso = { ...sso, configured: true, provider: body.provider, provider_name: name, domain, enforced: !!body.enforced,
            updated_at: new Date().toISOString(), updated_by: OWNER };
    return { ...sso };
  }
  return api.put<SsoSettings>("/settings/security/sso", { body });
}

export async function deleteSso(): Promise<void> {
  if (!API_CONFIGURED) {
    seed();
    await pause(120);
    sso = { ...sso, configured: false, provider: null, provider_name: null, domain: null, enforced: false };
    return;
  }
  await api.delete("/settings/security/sso");
}

// ---- audit -----------------------------------------------------------------------------------------

export async function downloadAuditRange(since: string, until: string): Promise<string> {
  return exportAuditCsv({ since, until });
}
