/** Security response headers for the web app (brief 295). Pure: next.config.ts calls `securityHeaders()`.
 *
 *  CSP: no `unsafe-eval` in production, `object-src 'none'`, `base-uri 'self'`, `frame-ancestors 'none'`.
 *  `script-src` still needs `'unsafe-inline'` for Next's bootstrap scripts until the app moves to per-request nonces (they
 *  would make every page dynamic); styles likewise. That is the one open ASVS V14 item (docs/security/asvs.md).
 *  Embed panels (/embed/...) are excluded: proxy.ts sets their own frame-ancestors from the signed token. */

export interface HeaderRule { source: string; headers: { key: string; value: string }[] }

/** Origins the browser may call: the API and the identity provider (from the environment), plus this site. */
function origin(url: string | undefined): string | null {
  if (!url) return null;
  try {
    return new URL(url).origin;
  } catch {
    return null;
  }
}

export function contentSecurityPolicy(env: Record<string, string | undefined> = process.env, dev = env.NODE_ENV !== "production"): string {
  const connect = ["'self'", origin(env.NEXT_PUBLIC_INGEST_URL), origin(env.NEXT_PUBLIC_SUPABASE_URL), origin(env.NEXT_PUBLIC_API_URL), origin(env.NEXT_PUBLIC_HMI_API_URL)]
    .filter((o): o is string => !!o);
  if (dev) connect.push("ws:", "http://localhost:*", "http://127.0.0.1:*");
  return [
    "default-src 'self'",
    `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    `img-src ${["'self'", "data:", "blob:", origin(env.NEXT_PUBLIC_SUPABASE_URL)].filter(Boolean).join(" ")}`,
    "font-src 'self' data:",
    `connect-src ${[...new Set(connect)].join(" ")}`,
    "worker-src 'self' blob:",
    "manifest-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

export function securityHeaders(env: Record<string, string | undefined> = process.env): HeaderRule[] {
  const dev = env.NODE_ENV !== "production";
  const common = [
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    { key: "Permissions-Policy", value: "camera=(self), microphone=(self), geolocation=(), payment=()" },
    { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
    ...(dev ? [] : [{ key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" }]),
  ];
  return [
    // Everything except embed panels gets the strict policy and may not be framed.
    {
      source: "/((?!embed).*)",
      headers: [
        ...common,
        { key: "Content-Security-Policy", value: contentSecurityPolicy(env, dev) },
        { key: "X-Frame-Options", value: "DENY" },
      ],
    },
    // Embed panels: the same hardening, but framing is decided by proxy.ts (frame-ancestors from the token).
    { source: "/embed/:path*", headers: common },
  ];
}
