/** Brief 279: browser errors and page timings, reported to our own API (`POST /telemetry/web`). Self-hosted: no
 *  third-party service. Errors are scrubbed here and again on the server, deduplicated, and rate limited so a render
 *  loop cannot flood the API. Only fixed fields are sent: name, message, page template, request id. No stack, no
 *  cookies, no form values, no user or tenant identity (the API knows the tenant from the session). */
import { pathTemplate, scrubText } from "./scrub";

export type WebError = { name: string; message: string; path: string; request_id?: string };
export type WebTiming = { path: string; ms: number };
export type Payload = { errors: WebError[]; timings: WebTiming[] };
export type Sender = (payload: Payload) => Promise<unknown>;

export const MAX_QUEUE = 10;
export const MAX_PER_MINUTE = 10;
const REQUEST_ID = /^[A-Za-z0-9_-]{1,64}$/;

export function createReporter(opts: { send: Sender; now?: () => number; enabled?: () => boolean }) {
  const now = opts.now ?? Date.now;
  const enabled = opts.enabled ?? (() => true);
  let errors: WebError[] = [];
  let timings: WebTiming[] = [];
  const seen = new Set<string>();
  let windowStart = 0;
  let inWindow = 0;

  function allowed(): boolean {
    const t = now();
    if (t - windowStart >= 60_000) { windowStart = t; inWindow = 0; }
    if (inWindow >= MAX_PER_MINUTE) return false;
    inWindow += 1;
    return true;
  }

  function reportError(error: unknown, ctx: { path?: string; requestId?: string | null } = {}): boolean {
    if (!enabled()) return false;
    const e = error instanceof Error ? error : new Error(typeof error === "string" ? error : "Unknown error");
    const item: WebError = {
      name: scrubText(e.name || "Error", 80),
      message: scrubText(e.message, 300),
      path: pathTemplate(ctx.path ?? (typeof location !== "undefined" ? location.pathname : "/")),
    };
    const rid = ctx.requestId ?? (e as { requestId?: string | null }).requestId;
    if (rid && REQUEST_ID.test(rid)) item.request_id = rid;
    const key = `${item.name}|${item.path}|${item.message.replace(/\d+/g, "#")}`;
    if (seen.has(key) || errors.length >= MAX_QUEUE || !allowed()) return false;
    seen.add(key);
    errors.push(item);
    return true;
  }

  function reportTiming(path: string, ms: number): void {
    if (!enabled() || !Number.isFinite(ms) || ms < 0 || timings.length >= MAX_QUEUE) return;
    timings.push({ path: pathTemplate(path), ms: Math.round(ms) });
  }

  /** Send what is queued. Failure to report is silent: reporting must never break the page. */
  async function flush(): Promise<number> {
    if (!errors.length && !timings.length) return 0;
    const payload = { errors, timings };
    errors = []; timings = [];
    try { await opts.send(payload); } catch { return 0; }
    return payload.errors.length + payload.timings.length;
  }

  return { reportError, reportTiming, flush, pending: () => errors.length + timings.length };
}
