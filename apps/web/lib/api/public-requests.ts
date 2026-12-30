/**
 * Brief 384: every request a page may send with nobody signed in, and the page that sends it. A public page that needs
 * a new one adds it here; `tests/browser/specs/stack/z-public-pages.stack.ts` fails on anything that is not listed.
 * `*` stands for one path segment.
 */
export interface PublicRequest { method: "GET" | "POST"; path: string; page: string }

export const PUBLIC_REQUESTS: readonly PublicRequest[] = [
  { method: "GET", path: "/health", page: "any page: is a sleeping server awake" },
  { method: "POST", path: "/telemetry/web", page: "any page: a browser error report" },
  { method: "GET", path: "/auth/sso/discover", page: "/login" },
  { method: "GET", path: "/hmi/view/*", page: "/hmi/{machine}" },
  { method: "GET", path: "/embed/machine/*", page: "/embed/machine/{id}" },
  { method: "GET", path: "/embed/line/*", page: "/embed/line/{id} and /screen/{line}" },
  { method: "GET", path: "/embed/scan/*", page: "/embed/scan/{tag} and /embed/tablet" },
  { method: "GET", path: "/public/it-review/*", page: "/it-review/{token}" },
  { method: "POST", path: "/public/it-review/*/questions", page: "/it-review/{token}" },
  { method: "POST", path: "/public/it-review/*/decision", page: "/it-review/{token}" },
  { method: "POST", path: "/public/trust/requests", page: "/trust" },
  { method: "GET", path: "/public/status/*", page: "/trust/status/{tenant}" },
  { method: "GET", path: "/public/board/*", page: "/tickets/board/{token}" },
  { method: "GET", path: "/public/guest/*", page: "/tickets/guest/{token}" },
  { method: "POST", path: "/public/guest/*/comments", page: "/tickets/guest/{token}" },
  { method: "GET", path: "/public/unsubscribe", page: "/unsubscribe" },
  { method: "POST", path: "/public/unsubscribe", page: "/unsubscribe" },
  { method: "GET", path: "/public/report-schedules/link", page: "/unsubscribe/reports" },
  { method: "POST", path: "/public/report-schedules/link", page: "/unsubscribe/reports" },
  { method: "GET", path: "/public/case-study-approvals/*", page: "/settings/case-studies/approve" },
  { method: "POST", path: "/public/case-study-approvals/*/approve", page: "/settings/case-studies/approve" },
  { method: "POST", path: "/public/case-study-approvals/*/request-changes", page: "/settings/case-studies/approve" },
];

export function isPublicRequest(method: string, path: string): boolean {
  const at = path.split("?")[0].split("/");
  return PUBLIC_REQUESTS.some((r) => {
    const want = r.path.split("/");
    return r.method === method && want.length === at.length && want.every((part, i) => part === "*" || part === at[i]);
  });
}
