"use client";
import { RouteError } from "@/components/ui/route-error";

/** Brief 268: a failure in this section shows a way out here, so the rest of the app (and this section's layout) stays up. */
export default function SectionError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <RouteError error={error} onRetry={reset} />;
}
