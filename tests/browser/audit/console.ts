import type { Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

/**
 * Brief 265: records everything a page says to the console that a person debugging would have to read past.
 * Used by specs/clean-console.spec.ts. Pure Playwright; no test runner state.
 */
export interface ConsoleFinding {
  url: string;
  kind: "console-error" | "console-warning" | "page-error" | "http-error" | "request-failed" | "react-warning";
  detail: string;
}

/** Statuses that are expected pages, not bugs: access denied and not found. */
const EXPECTED_STATUS = new Set([403, 404]);

/** React dev warnings that name a real bug (hydration, keys, invalid DOM nesting, act, unknown props). */
const REACT_BUG = /hydrat|did not match|unique "key"|each child in a list|validateDOMNesting|cannot (be a )?descendant|Cannot update a component|Maximum update depth|unknown prop|React does not recognize|controlled|uncontrolled|changing the (default|value)/i;

/** Lines of audit/console-allowlist.txt: `regex | reason`. Third-party noise only; a line with no reason is refused. */
export function loadAllowlist(file = join(__dirname, "console-allowlist.txt")): RegExp[] {
  const out: RegExp[] = [];
  for (const raw of readFileSync(file, "utf8").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const at = line.lastIndexOf(" | ");
    const reason = at < 0 ? "" : line.slice(at + 3).trim();
    if (!reason) throw new Error(`console-allowlist.txt: "${line}" has no reason (format: regex | reason)`);
    out.push(new RegExp(line.slice(0, at).trim()));
  }
  return out;
}

export function isAllowed(finding: ConsoleFinding, allow: RegExp[]): boolean {
  return allow.some((re) => re.test(finding.detail));
}

/** Console text with React's %s / %o placeholders filled from the message args. */
async function readable(msg: import("@playwright/test").ConsoleMessage): Promise<string> {
  let text = msg.text();
  if (/^Failed to load resource/.test(text) && msg.location().url) text += ` ${msg.location().url}`;
  if (text.includes("%s") || text.includes("%o")) {
    const args = await Promise.all(msg.args().slice(1).map((a) => a.jsonValue().catch(() => "?")));
    for (const a of args) text = text.replace(/%[so]/, String(a).slice(0, 120));
  }
  return text.replace(/\s+/g, " ").slice(0, 400);
}

/** Listens on a page. `current()` names the page being visited so a late message is blamed on the right one. */
export function watch(page: Page, current: () => string, findings: ConsoleFinding[]) {
  const origin = () => { try { return new URL(page.url()).origin; } catch { return ""; } };
  page.on("console", async (msg) => {
    const type = msg.type();
    if (type !== "error" && type !== "warning") return;
    const at = current();
    const detail = await readable(msg);
    // The matching 4xx/5xx is reported by the response listener with its URL; a bare "Failed to load resource" for an expected status is not a bug.
    const status = /status of (\d{3})/.exec(detail)?.[1];
    if (status && EXPECTED_STATUS.has(Number(status))) return;
    const kind = REACT_BUG.test(detail) ? "react-warning" : type === "error" ? "console-error" : "console-warning";
    findings.push({ url: at, kind, detail });
  });
  page.on("pageerror", (err) => findings.push({ url: current(), kind: "page-error", detail: String(err.message).replace(/\s+/g, " ").slice(0, 400) }));
  page.on("response", (res) => {
    const status = res.status();
    if (status < 400 || EXPECTED_STATUS.has(status)) return;
    const u = new URL(res.url());
    if (u.origin !== origin()) return;
    findings.push({ url: current(), kind: "http-error", detail: `${status} ${u.pathname}${u.search}` });
  });
  page.on("requestfailed", (req) => {
    const u = new URL(req.url());
    const why = req.failure()?.errorText ?? "failed";
    // A navigation or prefetch the next click replaced is cancelled by the browser, not by a bug.
    if (/ERR_ABORTED|NS_BINDING_ABORTED/.test(why)) return;
    findings.push({ url: current(), kind: "request-failed", detail: `${req.method()} ${u.origin === origin() ? u.pathname : u.origin + u.pathname} ${why}` });
  });
}
