"use client";
/** Small pieces the setup steps share (brief 196). */
import { useState, type ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button } from "@/components/ui/primitives";
import type { Setup } from "./types";

export type Saver = (fn: () => Promise<Setup>) => Promise<Setup | null>;

/** Runs a save, shows "Saving…", "Saved" or the error, and hands the new setup up. */
export function useSaver(onSaved: (s: Setup) => void): { save: Saver; busy: boolean; error: unknown; savedAt: number | null } {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const save: Saver = async (fn) => {
    setBusy(true); setError(null);
    try { const s = await fn(); onSaved(s); setSavedAt(Date.now()); return s; } catch (e) { setError(e); return null; } finally { setBusy(false); }
  };
  return { save, busy, error, savedAt };
}

export function SaveState({ busy, error, savedAt }: { busy: boolean; error: unknown; savedAt: number | null }) {
  return (
    <div aria-live="polite" className="min-h-5 text-xs text-ink-muted">
      {busy ? "Saving…" : savedAt ? "Saved. You can leave and come back to this step." : "Each change is saved as you go."}
      {error != null && <ErrorNotice error={error} className="mt-2" />}
    </div>
  );
}

export function StepFooter({ back, onBack, next, nextLabel = "Save and continue", onNext, busy, disabled }: {
  back?: boolean; onBack?: () => void; next?: boolean; nextLabel?: string; onNext?: () => void; busy?: boolean; disabled?: boolean; children?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-4">
      {back ? <Button onClick={onBack} className="min-h-11 md:min-h-0">Back</Button> : <span />}
      {next && <Button variant="primary" onClick={onNext} disabled={busy || disabled} className="min-h-11 md:min-h-0">{busy ? "Saving…" : nextLabel}</Button>}
    </div>
  );
}
