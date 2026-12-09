/** Sandbox services (brief 127): public, no login, no cookies. The token lives in sessionStorage only and is sent
 *  as X-Sandbox-Token. Offline (no API configured) they run on the in-memory mock. */
import { API_CONFIGURED } from "@/lib/api";
import * as M from "./mock";
import { TOKEN_KEY } from "./logic";
import type { AskResult, Cockpit, SandboxSession, Step, StepId } from "./types";

export class SandboxExpired extends Error {}

const base = () => (process.env.NEXT_PUBLIC_INGEST_URL ?? "").replace(/\/$/, "");
export const storedToken = () => (typeof window === "undefined" ? null : window.sessionStorage.getItem(TOKEN_KEY));

async function call<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
  const token = storedToken();
  const res = await fetch(`${base()}/public/sandbox${path}`, {
    method, credentials: "omit",
    headers: { ...(token ? { "X-Sandbox-Token": token } : {}), ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 410 || res.status === 401) { window.sessionStorage.removeItem(TOKEN_KEY); throw new SandboxExpired("This sandbox has expired. Start a new one."); }
  if (!res.ok) {
    const j = await res.json().catch(() => null);
    throw new Error(j?.error?.message ?? j?.detail ?? `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export async function createSandbox(): Promise<SandboxSession> {
  const s = API_CONFIGURED ? await call<SandboxSession>("POST", "") : M.mockCreate();
  if (s.token) window.sessionStorage.setItem(TOKEN_KEY, s.token);
  return s;
}
export async function getSession(): Promise<SandboxSession> { return API_CONFIGURED ? call("GET", "/session") : M.mockSession(); }
export async function getStep(id: StepId): Promise<Step> { return API_CONFIGURED ? call("GET", `/path/${id}`) : M.mockStep(id); }
export async function getCockpit(): Promise<Cockpit> { return API_CONFIGURED ? call("GET", "/cockpit") : M.mockCockpit(); }
export async function ask(question: string): Promise<AskResult> { return API_CONFIGURED ? call("POST", "/ask", { question }) : M.mockAsk(question); }
