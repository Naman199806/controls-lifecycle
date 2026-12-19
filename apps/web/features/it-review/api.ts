import { api, API_CONFIGURED } from "@/lib/api";
import { mockSelfCheck } from "./mock";
import type { SelfCheck, TrustRequestIn, TrustRequestOut } from "./types";

/** Live status for /it-review (scope plant:read). Offline it shows a labelled sample. */
export async function getSelfCheck(): Promise<SelfCheck> {
  if (!API_CONFIGURED) return mockSelfCheck();
  return api.get<SelfCheck>("/security/self-check");
}

/** The /trust page's questionnaire request: public, no login. */
export async function sendTrustRequest(body: TrustRequestIn): Promise<TrustRequestOut> {
  if (!API_CONFIGURED) return { received: true, message: "Sample mode: nothing was sent." };
  return api.post<TrustRequestOut>("/public/trust/requests", { body });
}
export { API_CONFIGURED as SELF_CHECK_USES_API };
