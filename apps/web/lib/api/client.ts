/** Small typed fetch wrapper over the generated OpenAPI types. Server errors follow
 *  `{ error: { code, message, request_id } }`; legacy `{ detail }` bodies are tolerated. */
import type { paths } from "./schema";
import { markServerUp } from "./server-status";
import { withRetry, type RetryOptions } from "./retry";
import { takeWarm, warmKey } from "./prefetch";
import {
  FIRST_CALL_TIMEOUT_MS, DOWN_MESSAGE, WOKE_RESEND_MESSAGE, healthProbe, isColdSignal, isFirstContact, waitForWake,
} from "./wake";

export type { paths };

const DEFAULT_TIMEOUT_MS = 30_000;

/** Brief 384: what the frame and the page under it both read, one a moment after the other. */
const SHARED_READS = /^\/(focus|org|plants|plants\/[^/]+\/lines|review\/pending|bulletin-alerts)$/;
export const SHARED_MS = 3_000;

export class ApiError extends Error {
  constructor(
    public readonly code: string,
    message: string,
    public readonly status: number,
    public readonly requestId: string | null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface ClientOptions {
  baseUrl?: string;
  apiKey?: string;
  timeoutMs?: number;
  fetch?: typeof fetch;
  /** Supabase access token for `Authorization: Bearer`; null when signed out. */
  getAccessToken?: () => Promise<string | null>;
  /** Tenant for `X-Tenant-ID`; defaults to the one set with setActiveTenantId. */
  getTenantId?: () => string | null;
  /** Detect a sleeping free-tier host and wait for it (default true). See ./wake.ts. */
  wakeOnColdStart?: boolean;
  /** GET retry with backoff (brief 188). Defaults: 2 retries. `{ retries: 0 }` turns it off. */
  retry?: RetryOptions;
}

let defaultTokenProvider: (() => Promise<string | null>) | undefined;
let activeTenantId: string | null = null;

/** The tenant every request acts in (`X-Tenant-ID`); null lets the API use the JWT's tenant. */
export function setActiveTenantId(id: string | null) {
  activeTenantId = id;
}

export function getActiveTenantId(): string | null {
  return activeTenantId;
}

/** Registers the session token source for the shared `api` client (set by the auth provider). */
export function setAccessTokenProvider(fn: (() => Promise<string | null>) | undefined) {
  defaultTokenProvider = fn;
}

let person = 0;
/** Somebody else is signed in, or nobody: an answer shared between parts of the frame is never shown to the next person. */
export function forgetSharedReads() {
  person += 1;
}

let sessionExpiredHandler: (() => void) | undefined;
/** Registered by the auth provider: called once when the API says the session is over (401). */
export function setSessionExpiredHandler(fn: (() => void) | undefined) {
  sessionExpiredHandler = fn;
}

export interface RequestOptions {
  query?: Record<string, string | number | boolean | undefined>;
  body?: unknown;
  /** Pass FormData for uploads; Content-Type is then left to the browser. */
  form?: FormData;
  /** One file as the whole request body (brief 203 ticket files); `type` becomes the Content-Type. */
  raw?: { body: Blob; type: string };
  timeoutMs?: number;
  signal?: AbortSignal;
}

type Method = "get" | "post" | "put" | "patch" | "delete";

function newRequestId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(16)}-${Math.random().toString(16).slice(2)}`;
}

export function createClient(opts: ClientOptions = {}) {
  const baseUrl = (opts.baseUrl ?? process.env.NEXT_PUBLIC_INGEST_URL ?? "").replace(/\/$/, "");
  const apiKey = opts.apiKey ?? process.env.NEXT_PUBLIC_API_KEY;
  const doFetch = opts.fetch ?? ((...a: Parameters<typeof fetch>) => fetch(...a));

  /** Brief 384: the reads on their way (and, for SHARED_READS, just answered). The frame's parts ask for the same
   *  things: one request does. */
  const shared = new Map<string, { answer: Promise<unknown>; until: number }>();

  function request<T>(method: Method, path: string, o: RequestOptions = {}): Promise<T> {
    // After a write, an answer asked for before it may be old: nobody joins it.
    // Nor one asked for while the write was on its way: the server may have answered it first.
    if (method !== "get") {
      shared.clear();
      const written = requestOnce<T>(method, path, o);
      const drop = () => shared.clear();
      written.then(drop, drop);
      return written;
    }
    // Brief 260: a hover or focus already asked for this read: use that answer (once, while fresh).
    if (!o.signal && !opts.fetch) { const hit = takeWarm<T>(warmKey(path, o.query)); if (hit) return hit; }
    if (o.signal) return read<T>(path, o);
    const key = JSON.stringify([person, opts.getTenantId ? opts.getTenantId() : activeTenantId, warmKey(path, o.query)]);
    const same = shared.get(key);
    if (same && Date.now() < same.until) return same.answer as Promise<T>;
    const entry = { answer: read<T>(path, o), until: Number.POSITIVE_INFINITY };
    shared.set(key, entry);
    const done = (keep: boolean) => {
      if (shared.get(key) !== entry) return;
      if (keep && SHARED_READS.test(path)) entry.until = Date.now() + SHARED_MS;
      else shared.delete(key);
    };
    entry.answer.then(() => done(true), () => done(false));
    return entry.answer as Promise<T>;
  }

  function read<T>(path: string, o: RequestOptions): Promise<T> {
    return withRetry(() => requestOnce<T>("get", path, o), o.signal, opts.retry);
  }

  async function requestOnce<T>(method: Method, path: string, o: RequestOptions = {}): Promise<T> {
    if (!baseUrl) throw new ApiError("CLIENT_NOT_CONFIGURED", "NEXT_PUBLIC_INGEST_URL is not set", 0, null);
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(o.query ?? {})) if (v !== undefined) qs.set(k, String(v));
    const url = `${baseUrl}${path}${qs.size ? `?${qs}` : ""}`;
    const requestId = newRequestId();
    const headers: Record<string, string> = { "X-Request-ID": requestId };
    if (apiKey) headers["X-API-Key"] = apiKey;
    const tokenSource = opts.getAccessToken ?? defaultTokenProvider;
    const token = tokenSource ? await tokenSource() : null;
    if (token) headers["Authorization"] = `Bearer ${token}`;
    const tenantId = opts.getTenantId ? opts.getTenantId() : activeTenantId;
    if (tenantId) headers["X-Tenant-ID"] = tenantId;
    let body: BodyInit | undefined;
    if (o.form) body = o.form;
    else if (o.raw) {
      headers["Content-Type"] = o.raw.type || "application/octet-stream";
      body = o.raw.body;
    } else if (o.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(o.body);
    }

    const fullTimeout = o.timeoutMs ?? opts.timeoutMs ?? DEFAULT_TIMEOUT_MS;
    const isRead = method === "get";
    if (opts.wakeOnColdStart === false) return send<T>(method, url, headers, body, fullTimeout, requestId, o.signal);

    // Brief 151: a sleeping host holds the first request ~60 s. Keep the first read short, then ask /health.
    const firstTimeout = isRead && isFirstContact() ? Math.min(fullTimeout, FIRST_CALL_TIMEOUT_MS) : fullTimeout;
    try {
      return await send<T>(method, url, headers, body, firstTimeout, requestId, o.signal);
    } catch (e) {
      if (!isColdSignal(e) || o.signal?.aborted) throw e;
      const probe = healthProbe(baseUrl, doFetch);
      if (await probe()) {
        markServerUp();
        // Up after all: our shortened first read was just too impatient. Anything else is a real error.
        if (isRead && firstTimeout < fullTimeout && e instanceof ApiError && e.code === "CLIENT_TIMEOUT") {
          return send<T>(method, url, headers, body, fullTimeout, requestId, o.signal);
        }
        throw e;
      }
      if (!(await waitForWake(probe))) throw new ApiError("SERVER_DOWN", DOWN_MESSAGE, 0, requestId);
      // Reads are safe to send again. A write may have reached the server before it slept: let the person resend.
      if (isRead) return send<T>(method, url, headers, body, fullTimeout, requestId, o.signal);
      throw new ApiError("SERVER_WOKE", WOKE_RESEND_MESSAGE, 0, requestId);
    }
  }

  async function send<T>(
    method: Method, url: string, headers: Record<string, string>, body: BodyInit | undefined,
    timeoutMs: number, requestId: string, signal?: AbortSignal,
  ): Promise<T> {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(new DOMException("timeout", "TimeoutError")), timeoutMs);
    signal?.addEventListener("abort", () => ctrl.abort(signal?.reason), { once: true });
    let res: Response;
    try {
      res = await doFetch(url, { method: method.toUpperCase(), headers, body, signal: ctrl.signal });
    } catch (e) {
      if (e instanceof DOMException && e.name === "TimeoutError") throw new ApiError("CLIENT_TIMEOUT", "Request timed out", 0, requestId);
      if (ctrl.signal.aborted) throw e;
      throw new ApiError("CLIENT_NETWORK", e instanceof Error ? e.message : "Network error", 0, requestId);
    } finally {
      clearTimeout(timer);
    }

    const rid = res.headers.get("X-Request-ID") ?? requestId;
    // Any HTTP answer from our API (not the host's proxy) means the server is awake.
    if (res.status !== 502 && res.status !== 503 && res.status !== 504) markServerUp();
    if (res.status === 401 && sessionExpiredHandler) {
      sessionExpiredHandler();
      throw new ApiError("SESSION_EXPIRED", "Your session ended. Sign in again to carry on.", 401, rid);
    }
    if (!res.ok) {
      let code = `HTTP_${res.status}`;
      let message = `Request failed (${res.status})`;
      try {
        const j = await res.json();
        if (j?.error) {
          code = j.error.code ?? code;
          message = j.error.message ?? message;
          return Promise.reject(new ApiError(code, message, res.status, j.error.request_id ?? rid));
        }
        if (j?.detail) message = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
      } catch {}
      throw new ApiError(code, message, res.status, rid);
    }
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  }

  return {
    get: <T = unknown>(path: string, o?: RequestOptions) => request<T>("get", path, o),
    post: <T = unknown>(path: string, o?: RequestOptions) => request<T>("post", path, o),
    put: <T = unknown>(path: string, o?: RequestOptions) => request<T>("put", path, o),
    patch: <T = unknown>(path: string, o?: RequestOptions) => request<T>("patch", path, o),
    delete: <T = unknown>(path: string, o?: RequestOptions) => request<T>("delete", path, o),
  };
}

export const api = createClient();
