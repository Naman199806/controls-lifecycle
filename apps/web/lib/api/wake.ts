/** Cold-start handling for a free API host that sleeps after 15 idle minutes (brief 151).
 *
 *  A sleeping host holds the first request for about a minute while it boots. Rather than show a
 *  generic error, the client keeps the first read short, then asks `/health`:
 *   - /health answers: the server is up and the request was just slow (or failed for its own reasons).
 *   - /health is silent: the server is waking. Say so ("Waking the server, about a minute"), poll /health,
 *     and send the request again once it answers. Concurrent requests share one wake.
 *  Past the wake budget the status becomes `down` and the error says so in plain words. */
import { ApiError } from "./client";
import { getServerStatus, markServerDown, markServerUp, markServerWaking } from "./server-status";

/** First read of a session (nothing has answered yet): a cold host would hold it ~60 s, so give up early. */
export const FIRST_CALL_TIMEOUT_MS = 10_000;
export const HEALTH_TIMEOUT_MS = 5_000;
export const WAKE_POLL_MS = 5_000;
/** Render documents "about one minute"; allow two before calling the server down. */
export const WAKE_BUDGET_MS = 120_000;
export const EXPECTED_WAKE_MS = 60_000;

export const WAKING_MESSAGE = "Waking the server, about a minute.";
export const DOWN_MESSAGE = "The server is not answering. It may be restarting; try again in a few minutes.";
export const WOKE_RESEND_MESSAGE = "The server was waking up and is ready now. Send that again.";

/** Errors that could mean "the host is asleep": no answer in time, no connection, or the proxy's 502/503/504. */
export function isColdSignal(e: unknown): boolean {
  if (!(e instanceof ApiError)) return false;
  if (e.code === "CLIENT_TIMEOUT" || e.code === "CLIENT_NETWORK") return true;
  return e.status === 502 || e.status === 503 || e.status === 504;
}

/** Render puts a free service to sleep after 15 minutes with no inbound traffic. */
export const HOST_SLEEPS_AFTER_MS = 15 * 60_000;

/** True when a slow read is likely a cold host: nothing has answered yet this session, or nothing has
 *  answered for 15 minutes (a tab left open overnight), so the host has probably gone back to sleep. */
export function isFirstContact(now: number = Date.now()): boolean {
  const s = getServerStatus();
  return s.state !== "up" || s.lastSyncAt == null || now - s.lastSyncAt >= HOST_SLEEPS_AFTER_MS;
}

export type Probe = () => Promise<boolean>;

/** GET {baseUrl}/health with its own short timeout. Never throws. */
export function healthProbe(baseUrl: string, doFetch: typeof fetch, timeoutMs = HEALTH_TIMEOUT_MS): Probe {
  return async () => {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await doFetch(`${baseUrl}/health`, { method: "GET", signal: ctrl.signal });
      return res.ok;
    } catch {
      return false;
    } finally {
      clearTimeout(timer);
    }
  };
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

let wakeInFlight: Promise<boolean> | null = null;

/** Poll the probe until it answers (true) or the budget runs out (false). Updates the shared status. */
export function waitForWake(probe: Probe, o: { budgetMs?: number; pollMs?: number } = {}): Promise<boolean> {
  if (wakeInFlight) return wakeInFlight;
  const budget = o.budgetMs ?? WAKE_BUDGET_MS;
  const poll = o.pollMs ?? WAKE_POLL_MS;
  markServerWaking();
  const run = async () => {
    const start = Date.now();
    for (;;) {
      if (await probe()) {
        markServerUp();
        return true;
      }
      if (Date.now() - start + poll > budget) {
        markServerDown();
        return false;
      }
      await sleep(poll);
    }
  };
  wakeInFlight = run().finally(() => {
    wakeInFlight = null;
  });
  return wakeInFlight;
}

/** Share of the expected wake that has passed, 0..0.95 (never "done" until the server answers). */
export function wakeProgress(wakingSince: number | null, now: number): number {
  if (wakingSince == null) return 0;
  return Math.max(0, Math.min(0.95, (now - wakingSince) / EXPECTED_WAKE_MS));
}

/** Tests only. */
export function resetWake() {
  wakeInFlight = null;
}
