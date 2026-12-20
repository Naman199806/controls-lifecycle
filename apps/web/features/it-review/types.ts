/** Shapes of GET /security/self-check and POST /public/trust/requests (brief 276). */
export type CheckStatus = "ok" | "warn" | "fail" | "unknown";

export interface SelfCheckItem {
  key: string;
  label: string;
  status: CheckStatus;
  detail: string;
  proof: string;
}

export interface SelfCheck {
  checked_at: string;
  overall: CheckStatus;
  checks: SelfCheckItem[];
}

export interface TrustRequestIn {
  name: string;
  email: string;
  company: string;
  note: string;
  website: string;
}

export interface TrustRequestOut {
  received: boolean;
  message: string;
}
