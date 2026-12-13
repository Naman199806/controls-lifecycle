import type { NextConfig } from "next";
import { qrRedirects } from "./features/floor/qr-redirect";

const nextConfig: NextConfig = {
  /* config options here */
  // /q/{code}: short link for a machine QR code (brief 132)
  redirects: async () => qrRedirects(),
  // Brief 188: smaller responses for old laptops on plant Wi-Fi.
  compress: true,
  poweredByHeader: false,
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
