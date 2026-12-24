"use client";
/**
 * "Your first day" on Home (brief 176): the six files the pilot kit asks for, why each matters in one line, a link to its
 * importer, and progress. A step is done when a file of its kind is imported. Dismissible once all six are in. Reads
 * only; nothing here writes to a plant system.
 */
import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Button, ButtonLink, Card, CardHeader, cx } from "@/components/ui/primitives";
import { usePersona } from "@/features/personas/persona-provider";
import { API_CONFIGURED } from "@/lib/api";
import { dismiss, emptyDemo, firstLineId, getFirstDayCounts, isDismissed } from "./first-day-api";
import { firstDayProgress, type FirstDayCounts } from "./first-day-logic";

export function FirstDayChecklist() {
  const { homeLineId } = usePersona();
  const [counts, setCounts] = useState<FirstDayCounts | null>(null);
  const [lineId, setLineId] = useState<string | null>(null);
  const [hidden, setHidden] = useState(true);

  useEffect(() => {
    let live = true;
    // The demo company has all its files in: the guide shows in sample mode only for `?empty=1`.
    if ((!API_CONFIGURED && !emptyDemo()) || isDismissed()) return;
    firstLineId(homeLineId).then(async (id) => {
      const c = await getFirstDayCounts(id);
      if (live) { setLineId(id); setCounts(c); setHidden(false); }
    }).catch(() => { /* the guide is a help, never a blocker: no counts, no panel */ });
    return () => { live = false; };
  }, [homeLineId]);

  if (hidden || !counts) return null;
  const p = firstDayProgress(counts, lineId);

  return (
    <Card aria-labelledby="first-day-title" className="mx-auto mb-4 max-w-[1400px]" data-testid="first-day">
      <CardHeader
        title={<span id="first-day-title">Your first day</span>}
        subtitle={p.allDone ? "All six files are in. Racklore has what it needs for this line." : "Six files, in this order. Each one unlocks something on its own."}
        actions={p.allDone
          ? <Button size="sm" onClick={() => { dismiss(); setHidden(true); }}>Dismiss</Button>
          : <Badge tone="accent">{p.label}</Badge>} />
      <div className="px-4 pt-3">
        <div role="progressbar" aria-label="First day progress" aria-valuemin={0} aria-valuemax={p.total} aria-valuenow={p.done}
          aria-valuetext={p.label} className="h-1.5 overflow-hidden rounded-full bg-surface-sunken">
          <div className="h-full bg-accent transition-[width] motion-reduce:transition-none" style={{ width: `${(p.done / p.total) * 100}%` }} />
        </div>
      </div>
      <ol className="divide-y divide-line">
        <li className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3">
          <div className="min-w-0 flex-1 basis-64">
            <p className="text-sm font-medium text-ink">Have the files already? Add them in one place</p>
            <p className="text-sm text-ink-muted">Drop any export: it says what the file is and takes it to the screen that reads it.</p>
          </div>
          <ButtonLink href="/add-data/files" size="sm" className="min-h-11 md:min-h-0">Add your files</ButtonLink>
        </li>
        {p.steps.map((s) => (
          <li key={s.key} data-step={s.key} data-done={s.done}
            className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3">
            <span aria-hidden className={cx("flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold tabular-nums",
              s.done ? "border-success bg-success text-white" : "border-line-strong text-ink-muted")}>{s.done ? "✓" : s.n}</span>
            <div className="min-w-0 flex-1 basis-64">
              <p className="text-sm font-medium text-ink">{s.title}{s.done && <span className="sr-only"> (done)</span>}</p>
              <p className="text-sm text-ink-muted">{s.why}</p>
            </div>
            {s.done
              ? <span className="text-sm text-ink-muted">Imported · <Link className="text-accent-strong underline" href={s.href}>Add more</Link></span>
              : <ButtonLink href={s.href} size="sm" variant={s === p.next ? "primary" : "secondary"} className="min-h-11 md:min-h-0">{s.cta}</ButtonLink>}
          </li>
        ))}
      </ol>
    </Card>
  );
}
