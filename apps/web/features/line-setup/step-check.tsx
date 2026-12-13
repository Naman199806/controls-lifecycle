"use client";
/** Step 5: check and finish (brief 196): what is set and what is missing, each with a link back to its step. Finish
 *  needs a station and a machine; the rest are reminders, not walls. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink } from "@/components/ui/primitives";
import { finishSetup } from "./api";
import { LineMap } from "./line-map";
import { stepIndex, STEPS } from "./logic";
import type { Setup } from "./types";
import { StepFooter } from "./wizard-bits";

export function CheckStep({ setup, onSaved, goto }: { setup: Setup; onSaved: (s: Setup) => void; goto: (n: number) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const missing = setup.checklist.filter((c) => !c.done);
  const base = `/lines/${encodeURIComponent(setup.line_id)}/setup`;
  return (
    <div className="space-y-5">
      {setup.finished_at && <p className="rounded-md border border-line bg-success-soft px-3 py-2 text-sm text-ink" role="status">Setup finished. {missing.length > 0 ? `${missing.length} things are still open below.` : ""} <Link className="font-medium underline" href={`/lines/${encodeURIComponent(setup.line_id)}`}>Open the line</Link></p>}
      <p className="text-sm text-ink-muted">{missing.length === 0 ? "Everything is set." : `${missing.length} of ${setup.checklist.length} still missing. Only a station and a machine are needed to finish; the rest make the pages more useful.`}</p>
      <ul className="divide-y divide-line rounded-md border border-line bg-surface" aria-label="Setup check list">
        {setup.checklist.map((c) => (
          <li key={c.key} className="flex flex-wrap items-center gap-2 px-3 py-2" data-testid={`check-${c.key}`} data-done={c.done ? "true" : "false"}>
            <span aria-hidden className={c.done ? "text-success" : "text-ink-faint"}>{c.done ? "✓" : "○"}</span>
            <span className="font-medium text-ink">{c.label}</span>
            <span className="sr-only">{c.done ? "set" : "missing"}</span>
            {!c.done && c.required && <Badge tone="danger">Needed to finish</Badge>}
            <span className="min-w-0 flex-1 truncate text-sm text-ink-muted" title={c.detail}>{c.detail}</span>
            {!c.done && <Link className="inline-flex min-h-11 items-center text-sm font-medium text-accent hover:underline md:min-h-0" href={`${base}?step=${stepIndex(c.step)}`}
              aria-label={`${c.label}: go to ${STEPS[stepIndex(c.step) - 1].label}`}>Fix in {STEPS[stepIndex(c.step) - 1].label.toLowerCase()}</Link>}
          </li>
        ))}
      </ul>
      {setup.stations.length > 0 && <LineMap stations={setup.stations} />}
      {error != null && <ErrorNotice error={error} />}
      <StepFooter back onBack={() => goto(4)} />
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" className="min-h-11 md:min-h-0" disabled={busy || !setup.ready || !!setup.finished_at} onClick={async () => {
          setBusy(true); setError(null);
          try { onSaved(await finishSetup(setup.line_id)); } catch (e) { setError(e); } finally { setBusy(false); }
        }}>{setup.finished_at ? "Finished" : busy ? "Finishing…" : "Finish setup"}</Button>
        <ButtonLink href={`/lines/${encodeURIComponent(setup.line_id)}`} className="min-h-11 md:min-h-0">Open the line</ButtonLink>
      </div>
    </div>
  );
}
