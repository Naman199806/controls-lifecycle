"use client";
import { RouteError } from "@/components/ui/route-error";

/** Catches any error below the root layout, so the shell (sidebar, bars) stays and the page shows a way out. */
export default function Error({ error, retry, reset }: { error: Error & { digest?: string }; retry?: () => void; reset?: () => void }) {
  return <RouteError error={error} onRetry={() => (retry ?? reset)?.()} />;
}
