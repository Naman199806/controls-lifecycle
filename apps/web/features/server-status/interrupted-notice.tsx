"use client";
/** "Interrupted, upload again" with one click (brief 151). Shown when the server restarted mid-job and could
 *  not safely run it again; `error.retry()` sends the same file once more. */
import { useState } from "react";
import { Button } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import type { JobInterruptedError } from "@/lib/api";

export function InterruptedNotice<T>({ error, onDone, className }: {
  error: JobInterruptedError;
  /** Called with the job's result after a successful retry. */
  onDone?: (result: T) => void;
  className?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [retryError, setRetryError] = useState<unknown>(null);

  async function again() {
    setBusy(true);
    setRetryError(null);
    try {
      onDone?.((await error.retry()) as T);
    } catch (e) {
      setRetryError(e);
    } finally {
      setBusy(false);
    }
  }

  if (retryError) return <ErrorNotice error={retryError} className={className} />;
  return (
    <div role="alert" data-job-interrupted className={`rounded-lg border border-accent/40 bg-accent-soft px-4 py-3 text-sm text-ink ${className ?? ""}`}>
      <p className="font-medium">Interrupted. The server restarted while this was running.</p>
      <p className="mt-0.5 text-xs text-ink-muted">Nothing was saved from this upload. Your file is still selected.</p>
      <Button variant="primary" size="sm" className="mt-2" onClick={again} disabled={busy}>
        {busy ? "Uploading again…" : "Upload again"}
      </Button>
    </div>
  );
}
