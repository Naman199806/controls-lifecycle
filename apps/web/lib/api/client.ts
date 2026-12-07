/** Small typed fetch wrapper over the generated OpenAPI types. Server errors follow
 *  `{ error: { code, message, request_id } }`; legacy `{ detail }` bodies are tolerated. */
import type { paths } from "./schema";

export type { paths };

const DEFAULT_TIMEOUT_MS = 30_000;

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

export interface RequestOptions {
  query?: Record<string, string | number | boolean | undefined>;
  body?: unknown;
  /** Pass FormData for uploads; Content-Type is then left to the browser. */
  form?: FormData;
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

  async function request<T>(method: Method, path: string, o: RequestOptions = {}): Promise<T> {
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
    else if (o.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(o.body);
    }

    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(new DOMException("timeout", "TimeoutError")), o.timeoutMs ?? opts.timeoutMs ?? DEFAULT_TIMEOUT_MS);
    o.signal?.addEventListener("abort", () => ctrl.abort(o.signal?.reason), { once: true });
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
