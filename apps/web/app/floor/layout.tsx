import type { Metadata, Viewport } from "next";
import { RegisterFloorSw } from "@/features/floor/register-sw";
import { FloorChrome } from "@/features/floor/floor-chrome";

/** Floor app (brief 110): installable (manifest), works offline (service worker scoped to /floor). */
export const metadata: Metadata = {
  title: "Floor · Racklore",
  description: "Scan a machine, see its faults, spares and SOPs, and log your work, even without signal.",
  manifest: "/manifest.webmanifest",
  appleWebApp: { capable: true, title: "Racklore", statusBarStyle: "black" },
};

export const viewport: Viewport = {
  themeColor: "#0f1720",
  width: "device-width",
  initialScale: 1,
};

export default function FloorLayout({ children }: LayoutProps<"/floor">) {
  return (
    <>
      <RegisterFloorSw />
      <FloorChrome>{children}</FloorChrome>
    </>
  );
}
