"use client";
/** What every route shows when it throws (brief 188): a plain message, "Try again", and a way home.
 *  Used by app/error.tsx (inside the shell) and app/global-error.tsx (when the shell itself fails). */
import Link from "next/link";
import { ErrorNotice } from "./error-notice";

const BTN = "inline-flex h-10 items-center rounded-md border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink hover:bg-surface-sunken md:h-9";

export function RouteError({ error, onRetry }: { error: Error & { digest?: string }; onRetry: () => void }) {
  return (
    <div data-route-error className="mx-auto max-w-xl space-y-3 py-10">
      <h1 className="text-lg font-semibold text-ink">This page hit a problem</h1>
      <p className="text-ink-muted">Nothing you saved was lost. Try again, or go back to the start.</p>
      <ErrorNotice error={error} />
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={onRetry} className={BTN}>Try again</button>
        <Link href="/" className={BTN}>Go to Home</Link>
      </div>
    </div>
  );
}
