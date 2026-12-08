"use client";
/** Registers public/sw.js for /floor only, so the floor app opens without signal. Other pages are untouched. */
import { useEffect } from "react";

export const SW_URL = "/sw.js";
export const SW_SCOPE = "/floor";

export function RegisterFloorSw() {
  useEffect(() => {
    if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return;
    if (process.env.NODE_ENV !== "production" && !window.location.search.includes("sw=1")) return;  // dev: opt in
    navigator.serviceWorker.register(SW_URL, { scope: SW_SCOPE }).catch(() => undefined);
  }, []);
  return null;
}
