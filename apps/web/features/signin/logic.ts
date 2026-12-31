/** Brief 385: which of our sentences an error gets on the first pages. Pure. */
import { ApiError } from "../../lib/api/client";

export function errorKey(error: unknown): string {
  if (!(error instanceof ApiError)) return "err.other";
  if (error.code === "CLIENT_NETWORK") return "err.network";
  if (error.code === "CLIENT_TIMEOUT") return "err.timeout";
  if (error.code === "SESSION_EXPIRED" || error.status === 401) return "err.session";
  if (error.status === 403) return "err.denied";
  if (error.status === 404) return "err.missing";
  if (error.status >= 500) return "err.server";
  return "err.other";
}

/** The sign-in service words its refusals in English: the person reads ours. */
export function sendErrorKey(error: { status?: number; code?: string } | null | undefined): string {
  if (error?.status === 429 || error?.code === "over_email_send_rate_limit") return "login.err_rate";
  if (error?.code === "validation_failed" || error?.code === "email_address_invalid") return "login.err_address";
  return "login.err_send";
}

/** An invite the server will not take (unknown, used, expired or replaced: it does not say which). */
export const inviteIsDead = (error: unknown): boolean => error instanceof ApiError && error.status === 404;
