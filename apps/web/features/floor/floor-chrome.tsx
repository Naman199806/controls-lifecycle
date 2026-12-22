"use client";
/** Wraps every /floor page (brief 251): the display settings (glove mode, sunlight) and, on the sub-pages, the offline banner.
 *  /floor itself shows the banner from inside the floor app, where it also knows the work logs waiting. */
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { DisplayProvider } from "./display-provider";
import { OfflineBanner } from "./offline-banner";
import "../floor-mode/floor-mode.css";

export function FloorChrome({ children }: { children: ReactNode }) {
  const path = usePathname();
  const sub = path !== "/floor" && path !== "/floor/";
  return (
    <DisplayProvider>
      {sub && <div className="mx-auto max-w-5xl px-4 pt-3" data-bare-banner><OfflineBanner /></div>}
      {children}
    </DisplayProvider>
  );
}
