"use client";
import { usePathname } from "next/navigation";
import { purposeFor } from "./page-purpose";

/** Brief 178: the header's one-line purpose for the current route (used when a page gives no description). */
export function PagePurposeLine() {
  const line = purposeFor(usePathname());
  return line ? <p data-page-purpose className="mt-1 max-w-2xl text-sm text-ink-muted">{line}</p> : null;
}
