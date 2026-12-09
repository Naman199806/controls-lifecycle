import type { Metadata } from "next";
import type { ReactNode } from "react";

/** Chrome-free pages shown inside other tools (CMMS side panels, Teams tabs, HMI browsers). Brief 117. */
export const metadata: Metadata = {
  title: "Racklore panel",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function EmbedLayout({ children }: { children: ReactNode }) {
  return children;
}
