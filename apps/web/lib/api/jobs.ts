/** Async job runner: POST /jobs/{kind} (or a full path such as /machines/{id}/ingest), then poll GET /jobs/{id} with backoff
 *  (1s doubling to 5s, giving up after 2 min). Returns null when the API has no
 *  /jobs route (404, older API) so callers fall back to the synchronous endpoint. */
import { ApiError } from "./client";
import type { JobAccepted, JobState, JobStatus } from "../types";

export const JOB_TIMEOUT_MS = 120_000;
export const FIRST_DELAY_MS = 1_000;
export const MAX_DELAY_MS = 5_000;

/** Next poll delay: 1s first, then doubling, capped at 5s. */
export function nextDelay(prev?: number): number {
  if (!prev) return FIRST_DELAY_MS;
  return Math.min(prev * 2, MAX_DELAY_MS);
}

export interface JobClient {
  get<T>(path: string, o?: { signal?: AbortSignal }): Promise<T>;
  post<T>(path: string, o?: { form?: FormData; signal?: AbortSignal }): Promise<T>;
}

export interface RunJobOptions {
  onState?: (state: JobState) => void;
  signal?: AbortSignal;
  sleep?: (ms: number) => Promise<void>;
  now?: () => number;
  timeoutMs?: number;
}

const defaultSleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

export async function runJob<T>(
  client: JobClient, kind: "ingest" | "nameplate" | `/${string}`, form: FormData, o: RunJobOptions = {},
): Promise<T | null> {
  const sleep = o.sleep ?? defaultSleep;
  const now = o.now ?? Date.now;
  const timeout = o.timeoutMs ?? JOB_TIMEOUT_MS;
  let accepted: JobAccepted;
  try {
    accepted = await client.post<JobAccepted>(kind.startsWith("/") ? kind : `/jobs/${kind}`, { form, signal: o.signal });
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
  o.onState?.("queued");
  const start = now();
  let delay: number | undefined;
  let last: JobStatus | null = null;
  for (;;) {
    delay = nextDelay(delay);
    if (now() - start + delay > timeout) {
      throw new ApiError("JOB_TIMEOUT", "The job did not finish within 2 minutes. Try again later.", 0, last?.request_id ?? null);
    }
    await sleep(delay);
    if (o.signal?.aborted) throw o.signal.reason ?? new Error("aborted");
    last = await client.get<JobStatus>(`/jobs/${encodeURIComponent(accepted.job_id)}`, { signal: o.signal });
    const state = last.state as JobState;
    o.onState?.(state);
    if (state === "succeeded") {
      if (last.result == null) throw new ApiError("JOB_NO_RESULT", "The job finished without a result.", 0, last.request_id ?? null);
      return last.result as T;
    }
    if (state === "failed") {
      throw new ApiError(last.error?.code ?? "JOB_FAILED", last.error?.message ?? "The job failed.", 0, last.request_id ?? null);
    }
  }
}
