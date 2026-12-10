"use client";
/** Before saving (brief 153): any form that creates stops, readings or counts calls `useBeforeSaveCheck` and shows
 *  `InputCheckNotice` when the fixed rules find something unusual. Nothing is blocked: the person saves anyway or
 *  fixes the entry. If the check itself fails, the form saves as it would have (a check must never stop work). */
import { useCallback, useState } from "react";
import { Badge, Button } from "@/components/ui/primitives";
import { checkEntries } from "./api";
import { beforeSaveText, RULE_SHORT } from "./logic";
import type { InputChecksFlag, InputChecksRequest, InputChecksResult } from "./types";

type Phase = "idle" | "checking" | "flagged";

/**
 * `submit(body, save)`: checks the entries, then calls `save()` straight away when nothing looks unusual (or the
 * check could not run). When something does, it holds and returns the flags; `saveAnyway()` then saves.
 */
export function useBeforeSaveCheck(lineId: string) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [result, setResult] = useState<InputChecksResult | null>(null);
  const [pending, setPending] = useState<null | (() => Promise<void> | void)>(null);

  const submit = useCallback(async (body: InputChecksRequest, save: () => Promise<void> | void) => {
    setPhase("checking");
    let r: InputChecksResult | null = null;
    try { r = await checkEntries(lineId, body); } catch { r = null; }
    if (r && r.flags.length) {
      setResult(r); setPending(() => save); setPhase("flagged");
      return r;
    }
    setResult(r); setPending(null); setPhase("idle");
    await save();
    return r;
  }, [lineId]);

  const saveAnyway = useCallback(async () => {
    const save = pending;
    setPending(null); setPhase("idle"); setResult(null);
    if (save) await save();
  }, [pending]);

  const fixIt = useCallback(() => { setPending(null); setPhase("idle"); }, []);

  return { phase, result, flags: result?.flags ?? [], submit, saveAnyway, fixIt };
}

export function InputCheckNotice({ flags, onSaveAnyway, onFix, busy = false }: {
  flags: InputChecksFlag[]; onSaveAnyway: () => void; onFix: () => void; busy?: boolean;
}) {
  const text = beforeSaveText(flags);
  if (!text) return null;
  return (
    <div role="status" aria-live="polite" className="rounded-lg border border-accent/50 bg-accent-soft px-4 py-3 text-sm">
      <p className="font-medium text-ink">{text}</p>
      <ul className="mt-2 space-y-1">
        {flags.map((f) => (
          <li key={`${f.ref}-${f.rule}`} className="text-xs text-ink-muted">
            <span className="mr-1.5"><Badge tone="accent">Rule check</Badge></span>
            {RULE_SHORT[f.rule] ?? f.rule_label}
            <details className="mt-0.5 inline-block align-top sm:ml-2">
              <summary className="cursor-pointer text-ink-muted underline decoration-dotted underline-offset-2">Source</summary>
              <span className="mt-1 block max-w-prose text-ink-faint">{f.source}</span>
            </details>
          </li>
        ))}
      </ul>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="primary" onClick={onFix} disabled={busy}>Fix it</Button>
        <Button onClick={onSaveAnyway} disabled={busy}>Save anyway</Button>
      </div>
    </div>
  );
}
