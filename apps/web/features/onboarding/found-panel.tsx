"use client";
/** "Here is what Racklore found" after the first stop-log import (brief 176): stops counted, rows skipped and why, the
 *  baseline window, and a link to Results. Counts come from the import's own result; nothing is estimated here. */
import { useEffect, useState } from "react";
import { ButtonLink, Card } from "@/components/ui/primitives";
import { RESULTS_HREF } from "@/features/focus/items";
import type { TableImportResult } from "@/features/table-import/types";
import { baselineWindow } from "./first-day-api";
import { foundSummary } from "./first-day-logic";

export function FoundPanel({ result, lineId }: { result: Pick<TableImportResult, "imported" | "summary" | "target">; lineId: string }) {
  const [win, setWin] = useState<string | null>(null);
  useEffect(() => { let live = true; baselineWindow(lineId).then((w) => { if (live) setWin(w); }); return () => { live = false; }; }, [lineId]);
  if (result.target !== "stops") return null;
  const f = foundSummary(result, win);
  return (
    <Card aria-labelledby="found-title" className="px-4 py-4 sm:px-6" data-testid="found-panel">
      <h2 id="found-title" className="text-sm font-semibold text-ink">Here is what Racklore found</h2>
      <ul className="mt-2 space-y-1 text-sm text-ink-muted">
        <li><span className="font-medium text-ink">{f.headline}.</span></li>
        {f.reasons.map((r) => <li key={r}>Skipped, {r}.</li>)}
        {f.skipped === 0 && <li>Nothing skipped.</li>}
        <li>{f.baseline ? <>Baseline window: <span className="tabular-nums text-ink">{f.baseline}</span>, the days before the pilot that Results compares against.</>
          : "The baseline window is set when the pilot starts; Results compares against it."}</li>
      </ul>
      <div className="mt-3"><ButtonLink variant="primary" href={RESULTS_HREF} className="h-10">See Results</ButtonLink></div>
    </Card>
  );
}
