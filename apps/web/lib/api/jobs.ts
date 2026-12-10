/** Async job runner: POST /jobs/{kind} (or a full path such as /machines/{id}/ingest), then poll GET /jobs/{id} with backoff
 *  (1s doubling to 5s, giving up after 2 min). Returns null when the API has no
 *  /jobs route (404, older API) so callers fall back to the synchronous endpoint. */
import { ApiError } from "./client";
import type { JobAccepted, JobState, JobStatus } from "../types";

export const JOB_TIMEOUT_MS = 120_000;
export const FIRST_DELAY_MS = 1_000;
export const MAX_DELAY_MS = 5_000;
/** A status poll slower than this was held by a waking server (see ./wake.ts). */
export const SLOW_POLL_MS = 10_000;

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

export const INTERRUPTED_CODE = "JOB_INTERRUPTED";
export const INTERRUPTED_MESSAGE = "Interrupted: the server restarted while this was running. Upload again.";

/** The server restarted mid-job and could not safely run it again (brief 151). `retry()` sends the same
 *  upload once more, so the screen can offer one "Upload again" button instead of a dead end. */
export class JobInterruptedError extends ApiError {
  constructor(requestId: string | null, public readonly retry: () => Promise<unknown>) {
    super(INTERRUPTED_CODE, INTERRUPTED_MESSAGE, 0, requestId);
    this.name = "JobInterruptedError";
  }
}

export function isJobInterrupted(e: unknown): e is JobInterruptedError {
  return e instanceof JobInterruptedError;
}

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
  let start = now();
  let delay: number | undefined;
  let last: JobStatus | null = null;
  for (;;) {
    delay = nextDelay(delay);
    if (now() - start + delay > timeout) {
      throw new ApiError("JOB_TIMEOUT", "The job did not finish within 2 minutes. Try again later.", 0, last?.request_id ?? null);
    }
    await sleep(delay);
    if (o.signal?.aborted) throw o.signal.reason ?? new Error("aborted");
    const asked = now();
    last = await client.get<JobStatus>(`/jobs/${encodeURIComponent(accepted.job_id)}`, { signal: o.signal });
    // A poll that waited for a sleeping server to wake (brief 151) does not count against the job's 2 minutes:
    // the server re-queues the job after it boots, and the person should see it finish, not a timeout.
    const waited = now() - asked;
    if (waited > SLOW_POLL_MS) start += waited;
    const state = last.state as JobState;
    if ((state as string) !== "interrupted") o.onState?.(state);
    if (state === "succeeded") {
      if (last.result == null) throw new ApiError("JOB_NO_RESULT", "The job finished without a result.", 0, last.request_id ?? null);
      return last.result as T;
    }
    if ((last.state as string) === "interrupted") {
      o.onState?.("failed");
      throw new JobInterruptedError(last.request_id ?? null, () => runJob<T>(client, kind, form, o));
    }
    if (state === "failed") {
      throw new ApiError(last.error?.code ?? "JOB_FAILED", last.error?.message ?? "The job failed.", 0, last.request_id ?? null);
    }
  }
}
