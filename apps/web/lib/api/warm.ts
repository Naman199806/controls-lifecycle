"use client";
/** Brief 260: hover / focus helpers. Route code from Next's router, and (when the API is configured) the read the page will make. */
import { useRouter } from "next/navigation";
import { useMemo } from "react";
import { api, type RequestOptions } from "./client";
import { warm, warmKey } from "./prefetch";

const CONFIGURED = !!process.env.NEXT_PUBLIC_INGEST_URL;

/** Start a GET now so the screen's own GET finds it ready. Offline demo: nothing to fetch. */
export function warmGet(path: string, o?: Pick<RequestOptions, "query">): void {
  if (!CONFIGURED) return;
  warm(warmKey(path, o?.query), () => api.get(path, o));
}

/** `{ onPointerEnter, onFocus }` for a link: load its route code, and optionally the data it will read. */
export function useIntent() {
  const router = useRouter();
  return useMemo(() => (href: string, data?: () => void) => {
    const go = () => { router.prefetch(href); data?.(); };
    return { onPointerEnter: go, onFocus: go };
  }, [router]);
}
