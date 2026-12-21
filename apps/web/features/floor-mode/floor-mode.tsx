"use client";
/** Wraps a floor page that lives outside /floor (my work, capture, handover) so glove mode and the glare theme apply
 *  to it too (brief 304). /floor itself uses the floor app's DisplayProvider. */
import type { ReactNode } from "react";
import { useDeviceMode } from "./device";
import "./floor-mode.css";

export function FloorMode({ children }: { children: ReactNode }) {
  const { glove, contrast } = useDeviceMode();
  return <div data-floor-mode data-floor-glove={glove ? "on" : "off"} data-floor-contrast={contrast ? "on" : "off"}>{children}</div>;
}
