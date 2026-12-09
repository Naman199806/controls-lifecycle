import type { NextConfig } from "next";
import { qrRedirects } from "./features/floor/qr-redirect";

const nextConfig: NextConfig = {
  /* config options here */
  // /q/{code}: short link for a machine QR code (brief 132)
  redirects: async () => qrRedirects(),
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
