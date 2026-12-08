/** The OEM and integrator portal (brief 100): its own shell, outside the plant app's navigation. */
import type { ReactNode } from "react";
import { OemShell } from "@/features/oem/oem-shell";

export const metadata = { title: "OEM portal · Racklore AI" };

export default function OemLayout({ children }: { children: ReactNode }) {
  return <OemShell>{children}</OemShell>;
}
