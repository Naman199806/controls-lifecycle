/**
 * Brief 268: make any page fail on purpose, in the offline demo, so a browser test can prove every page has a way out.
 *
 *   localStorage["racklore.test.failure"] = '{"mode":"500"}'                       (500 | timeout | offline | 403 | 404 | empty)
 *   localStorage["racklore.test.failure"] = '{"mode":"500","only":"/machines"}'    (only while the page path starts with this)
 *
 * Read by `useLoad` only when no API is configured, so a real server is never affected.
 */
import { ApiError } from "./client";

export const FAILURE_KEY = "racklore.test.failure";
export type FailureMode = "500" | "timeout" | "offline" | "403" | "404" | "empty";
export interface Failure { mode: FailureMode; only?: string }

const MODES: FailureMode[] = ["500", "timeout", "offline", "403", "404", "empty"];

export function readFailure(raw: string | null): Failure | null {
  if (!raw) return null;
  try {
    const v = JSON.parse(raw) as { mode?: unknown; only?: unknown };
    if (!MODES.includes(v.mode as FailureMode)) return null;
    return { mode: v.mode as FailureMode, only: typeof v.only === "string" ? v.only : undefined };
  } catch { return null; }
}

export function failureError(mode: Exclude<FailureMode, "empty">): ApiError {
  switch (mode) {
    case "500": return new ApiError("STORE_UNAVAILABLE", "The server had a problem.", 500, "test-500");
    case "timeout": return new ApiError("CLIENT_TIMEOUT", "Request timed out", 0, "test-timeout");
    case "offline": return new ApiError("CLIENT_NETWORK", "Failed to fetch", 0, "test-offline");
    case "403": return new ApiError("AUTH_FORBIDDEN", "Forbidden", 403, "test-403");
    case "404": return new ApiError("NOT_FOUND", "Not found", 404, "test-404");
  }
}

/** An empty answer in the shape the page expects: [] for a list, `items: []` for a page of items, else unchanged. */
export function emptied<T>(data: T): T {
  if (Array.isArray(data)) return [] as unknown as T;
  if (data && typeof data === "object" && Array.isArray((data as { items?: unknown }).items)) return { ...data, items: [] } as T;
  return data;
}

export function activeFailure(): Failure | null {
  if (typeof window === "undefined" || process.env.NEXT_PUBLIC_INGEST_URL) return null;
  let f: Failure | null = null;
  try { f = readFailure(window.localStorage.getItem(FAILURE_KEY)); } catch { /* storage blocked */ }
  if (!f) return null;
  if (f.only && !window.location.pathname.startsWith(f.only)) return null;
  return f;
}

/** Wraps a load: runs it normally, or fails/empties it when a test asked for that. */
export async function withFailure<T>(run: () => Promise<T>): Promise<T> {
  const f = activeFailure();
  if (!f) return run();
  if (f.mode === "empty") return emptied(await run());
  await new Promise((r) => setTimeout(r, f.mode === "timeout" ? 400 : 50));
  throw failureError(f.mode);
}

/** True when an API error message carries no specific reason ("Not Found"), so the page may say it in plain words instead. */
export function isGenericReason(message: string | null | undefined): boolean {
  const m = (message ?? "").trim();
  return m === "" || /^(not found|forbidden|request failed\b.*|http \d+.*)$/i.test(m);
}
