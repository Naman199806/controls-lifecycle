/** Sign-in SSO discovery (brief 111): before the password/magic-link step, ask the public
 *  `GET /auth/sso/discover` whether this address's domain signs in through SSO. Pure apart from
 *  the injected `get`; a failed lookup returns null so sign-in is never blocked. Tested in sso.test.ts. */
import type { components } from "../api/schema";

export type SsoDiscover = components["schemas"]["SsoDiscoverOut"];

export type SsoView =
  | { mode: "email" }
  | { mode: "sso-optional" | "sso-only"; label: string; url: string };

type Get = (path: string, o?: { query?: Record<string, string> }) => Promise<unknown>;

/** The trimmed address when it looks complete enough to look up, else null. */
export function ssoLookupEmail(raw: string): string | null {
  const e = raw.trim();
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e) && e.length <= 320 ? e : null;
}

/** What the sign-in form shows for a discover result. No authorize URL means email sign-in. */
export function ssoView(d: Partial<SsoDiscover> | null): SsoView {
  if (!d?.sso || !d.authorize_url) return { mode: "email" };
  const label = d.provider_name ? `Continue with ${d.provider_name} SSO` : "Continue with SSO";
  return { mode: d.enforced ? "sso-only" : "sso-optional", label, url: d.authorize_url };
}

export async function discoverSso(email: string, redirectTo: string, get: Get): Promise<SsoDiscover | null> {
  const e = ssoLookupEmail(email);
  if (!e) return null;
  try {
    return (await get("/auth/sso/discover", { query: { email: e, redirect_to: redirectTo } })) as SsoDiscover;
  } catch {
    return null;
  }
}
