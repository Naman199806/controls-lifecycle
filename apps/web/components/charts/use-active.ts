"use client";
/** One point is "active" at a time: by pointer, by finger or by the arrow keys. Enter or a click opens its source. */
import { useRouter } from "next/navigation";
import { useCallback, useState, type KeyboardEvent } from "react";
import { nextIndex } from "./spec";

export function useActive(hrefs: (string | undefined)[]) {
  const router = useRouter();
  const [active, setActive] = useState<number | null>(null);
  const open = useCallback((i: number | null) => {
    const href = i == null ? undefined : hrefs[i];
    if (href) router.push(href);
  }, [hrefs, router]);
  const go = useCallback((href?: string) => { if (href) router.push(href); }, [router]);
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "Escape") { setActive(null); return; }
    if (e.key === "Enter" || e.key === " ") { if (active != null && hrefs[active]) { e.preventDefault(); open(active); } return; }
    if (!["ArrowRight", "ArrowLeft", "ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    const n = nextIndex(active ?? -1, e.key, hrefs.length);
    setActive(n < 0 ? null : n);
  };
  return { active, setActive, open, go, onKeyDown };
}
