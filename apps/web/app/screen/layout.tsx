import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

/** Chrome-free kiosk pages for a TV or tablet by the line (brief 251). */
export const metadata: Metadata = {
  title: "Line screen · Racklore",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};
export const viewport: Viewport = { themeColor: "#12161a", width: "device-width", initialScale: 1 };

export default function ScreenLayout({ children }: { children: ReactNode }) {
  return children;
}
