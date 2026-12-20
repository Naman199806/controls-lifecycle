import type { NextConfig } from "next";
import { PAGE_FALLBACKS } from "./components/shell/fallbacks";
import { qrRedirects } from "./features/floor/qr-redirect";
import { securityHeaders } from "./next.config.security";

const nextConfig: NextConfig = {
  /* config options here */
  // /q/{code}: short link for a machine QR code (brief 132)
  redirects: async () => qrRedirects(),
  // Brief 231: stand-ins for pages other briefs build; a real page always wins (components/shell/fallbacks.ts).
  rewrites: async () => ({ beforeFiles: [], afterFiles: [], fallback: PAGE_FALLBACKS }),
  // Brief 188: smaller responses for old laptops on plant Wi-Fi.
  compress: true,
  poweredByHeader: false,
  // Brief 295: strict security headers (CSP, HSTS, frame-ancestors) on every page; see next.config.security.ts.
  headers: async () => (securityHeaders(), []), // BISECT: web headers off
  // Brief 245: `npm run analyze` builds with source maps so scripts/first-load.mjs --modules can attribute bytes to files.
  productionBrowserSourceMaps: process.env.ANALYZE === "1",
  experimental: { optimizePackageImports: ["@supabase/supabase-js"] },
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
