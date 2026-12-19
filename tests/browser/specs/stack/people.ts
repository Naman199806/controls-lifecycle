import { expect, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";

/**
 * Brief 271: one seeded person per department on the real stack (tests/stack/people.py), and the two ways a spec
 * uses them.
 *
 *  - `as(browser, department)` opens a browser context already signed in as that person. The first call for a person
 *    signs in through the magic-link flow and saves the browser's sign-in state to STACK_AUTH_DIR; every later call,
 *    in any spec file, loads the saved state instead of signing in again. That keeps the stack job short.
 *  - `api(department)` is the same person on the API alone (a bearer token), for the checks that need no screen: what
 *    the matrix refuses, and the data a journey needs before it starts. It is what the web app sends, so the API
 *    decides exactly as it does for a person on a screen.
 *
 * The sign-in stand-in is tests/stack/fake_auth.py. Synthetic people only.
 */
export type Department = "plant_leadership" | "production" | "maintenance" | "quality" | "controls" | "process_engineering"
  | "continuous_improvement" | "npi";
export type Who = { email: string; name: string; user_id: string };

const AUTH = process.env.STACK_AUTH_URL ?? "http://127.0.0.1:9166";
const API = process.env.STACK_API_URL ?? "http://127.0.0.1:8166";
const DIR = process.env.STACK_AUTH_DIR ?? path.resolve(__dirname, "../../../stack/out/auth");
export const OWNER = process.env.STACK_EMAIL ?? "demo.owner@lakeside-bottling.example";
export const PEOPLE: Record<Department, Who> = JSON.parse(process.env.STACK_PEOPLE ?? "{}");

export function who(department: Department): Who {
  const p = PEOPLE[department];
  if (!p) throw new Error(`No seeded person for ${department}: run the specs through tests/stack/stack.py`);
  return p;
}

/** The magic link the stand-in "mailed" to `email`, after asking the login page to send it. */
async function signIn(page: Page, email: string): Promise<void> {
  await page.goto("/plants");
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("Work email").fill(email);
  await page.getByRole("button", { name: "Email me a sign-in link" }).click();
  const res = await page.request.get(`${AUTH}/_test/magic-link?email=${encodeURIComponent(email)}`);
  expect(res.ok()).toBeTruthy();
  await page.goto((await res.json()).link);
  await expect(page).toHaveURL(/\/plants(\/.*)?$/);
}

const inFlight = new Map<string, Promise<string>>();

/** The saved sign-in state of `email`: made once per run (per worker process), reused after that. */
function stateFor(browser: Browser, email: string): Promise<string> {
  const file = path.join(DIR, `${email.split("@")[0]}.json`);
  const key = `${process.pid}:${file}`;
  let p = inFlight.get(key);
  if (!p) {
    p = (async () => {
      if (existsSync(file)) return file;   // stack.py empties the folder each time it starts: never an old stack's state
      mkdirSync(DIR, { recursive: true });
      const ctx = await browser.newContext({ baseURL: process.env.STACK_WEB_URL ?? "http://localhost:3166" });
      try {
        await signIn(await ctx.newPage(), email);
        await ctx.storageState({ path: file });
      } finally {
        await ctx.close();
      }
      return file;
    })();
    inFlight.set(key, p);
  }
  return p;
}

/** A page signed in as the department's person. Close the returned context when done. */
export async function as(browser: Browser, department: Department | "owner"): Promise<{ context: BrowserContext; page: Page }> {
  const email = department === "owner" ? OWNER : who(department).email;
  const file = await stateFor(browser, email);
  const context = await browser.newContext({ storageState: file, baseURL: process.env.STACK_WEB_URL ?? "http://localhost:3166" });
  return { context, page: await context.newPage() };
}

// ---- the API alone --------------------------------------------------------------------------------------------------

export type Reply = { status: number; body: any };

export class Api {
  constructor(private token: string) {}

  async call(method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE", url: string, body?: unknown): Promise<Reply> {
    const res = await fetch(`${API}${url}`, {
      method,
      headers: { Authorization: `Bearer ${this.token}`, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await res.text();
    let parsed: any = text;
    try { parsed = text ? JSON.parse(text) : null; } catch { /* not JSON: keep the text */ }
    return { status: res.status, body: parsed };
  }
  get = (url: string) => this.call("GET", url);
  post = (url: string, body?: unknown) => this.call("POST", url, body ?? {});
  put = (url: string, body?: unknown) => this.call("PUT", url, body ?? {});
}

const tokens = new Map<string, Promise<string>>();

/** A bearer token for `email`, through the stand-in's PKCE magic-link flow (the same calls the web app makes). */
async function tokenFor(email: string): Promise<string> {
  const verifier = "v".repeat(48);
  const otp = await fetch(`${AUTH}/auth/v1/otp`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, code_challenge: verifier, code_challenge_method: "plain" }),
  });
  if (!otp.ok) throw new Error(`sign-in link for ${email}: ${otp.status}`);
  const { link } = await (await fetch(`${AUTH}/_test/magic-link?email=${encodeURIComponent(email)}`)).json();
  const verify = await fetch(link, { redirect: "manual" });
  const code = new URL(verify.headers.get("location") ?? "", "http://x").searchParams.get("code");
  if (!code) throw new Error(`no code for ${email}`);
  const res = await fetch(`${AUTH}/auth/v1/token?grant_type=pkce`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ auth_code: code, code_verifier: verifier }),
  });
  if (!res.ok) throw new Error(`token for ${email}: ${res.status}`);
  return (await res.json()).access_token;
}

export function api(department: Department | "owner"): Promise<Api> {
  const email = department === "owner" ? OWNER : who(department).email;
  let t = tokens.get(email);
  if (!t) { t = tokenFor(email); tokens.set(email, t); }
  return t.then((token) => new Api(token));
}

/** The seeded plant and its lines, as the API lists them. */
export async function plantAndLines(a: Api): Promise<{ plantId: string; lines: { id: string; name: string }[] }> {
  const plants = await a.get("/plants");
  expect(plants.status).toBe(200);
  const list = plants.body.items ?? plants.body;
  const plantId = list[0].id as string;
  const lines = await a.get(`/plants/${plantId}/lines`);
  expect(lines.status).toBe(200);
  return { plantId, lines: (lines.body.items ?? lines.body).map((l: any) => ({ id: l.id as string, name: l.name as string })) };
}

/** A refusal shows the person what they cannot do, in words (never a stack trace or a bare code). */
export function expectRefused(r: Reply, words: RegExp): void {
  expect(r.status, JSON.stringify(r.body)).toBe(403);
  const message = String(r.body?.error?.message ?? r.body?.detail ?? "");
  expect(message).toMatch(words);
}
