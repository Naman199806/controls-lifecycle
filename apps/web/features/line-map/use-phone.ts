"use client";
import { useSyncExternalStore } from "react";

const QUERY = "(max-width: 767px)";

function subscribe(changed: () => void) {
  const m = window.matchMedia(QUERY);
  m.addEventListener("change", changed);
  return () => m.removeEventListener("change", changed);
}

/** A phone gets the list; only one of the two is ever rendered, so each machine is in the tab order once. */
export const usePhone = () => useSyncExternalStore(subscribe, () => window.matchMedia(QUERY).matches, () => false);
