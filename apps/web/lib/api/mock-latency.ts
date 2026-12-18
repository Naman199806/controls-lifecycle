/**
 * Brief 260: the offline demo answers after a short pause so it behaves like a server. A browser test can make that
 * pause long, or make a call fail with a 500, to prove the screen shows the change at once and puts it back:
 *
 *   localStorage["racklore.test.api"] = '{"delay":1500,"fail":["pm.review","alert.ack"]}'     ("*" fails everything)
 *
 * Only the mock paths call this (they run when no API is configured), so a real server is never affected.
 */
import { ApiError } from "./client";

const KEY = "racklore.test.api";
export interface TestApi { delay?: number; fail?: string[] }

export function readTestApi(raw: string | null): TestApi {
  if (!raw) return {};
  try {
    const v = JSON.parse(raw) as TestApi;
    return { delay: typeof v.delay === "number" && v.delay >= 0 ? Math.min(v.delay, 30_000) : undefined, fail: Array.isArray(v.fail) ? v.fail.filter((x) => typeof x === "string") : undefined };
  } catch { return {}; }
}

export function shouldFail(t: TestApi, kind: string): boolean {
  return !!t.fail && (t.fail.includes("*") || t.fail.includes(kind));
}

/** Wait like a server would (`ms`, or the test's delay); throw a 500 when the test asks this call to fail. */
export async function mockPause(kind: string, ms = 150): Promise<void> {
  let t: TestApi = {};
  try { t = readTestApi(typeof window === "undefined" ? null : window.localStorage.getItem(KEY)); } catch { /* storage blocked */ }
  await new Promise((r) => setTimeout(r, t.delay ?? ms));
  if (shouldFail(t, kind)) throw new ApiError("TEST_SERVER_ERROR", "The server could not save that (test failure).", 500, null);
}
