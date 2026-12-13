/** One shared retry for GET requests (brief 188). Plant Wi-Fi drops for a second or two: a read that failed
 *  on the connection (or a proxy 502/503/504) is sent again after a short wait, up to twice. Writes never retry. */
import { ApiError } from "./client";

export const MAX_RETRIES = 2;
const BASE_MS = 400;
const CAP_MS = 3_600;

export interface RetryOptions {
  /** Retries after the first attempt (default 2). */
  retries?: number;
  /** Injected in tests. */
  sleep?: (ms: number) => Promise<void>;
}

/** 400, 1200, 3600 ms, then capped. */
export function backoffMs(attempt: number): number {
  return Math.min(CAP_MS, BASE_MS * 3 ** attempt);
}

export function isRetryable(e: unknown): boolean {
  if (!(e instanceof ApiError)) return false;
  return e.code === "CLIENT_NETWORK" || e.status === 502 || e.status === 503 || e.status === 504;
}

export const realSleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

export async function withRetry<T>(run: () => Promise<T>, signal: AbortSignal | undefined, o: RetryOptions = {}): Promise<T> {
  const retries = o.retries ?? MAX_RETRIES;
  const sleep = o.sleep ?? realSleep;
  for (let attempt = 0; ; attempt++) {
    try {
      return await run();
    } catch (e) {
      if (attempt >= retries || signal?.aborted || !isRetryable(e)) throw e;
      await sleep(backoffMs(attempt));
      if (signal?.aborted) throw e;
    }
  }
}
