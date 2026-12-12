"use client";
/**
 * What changed this week, and why (brief 157). A card for the line cockpit: the rule's one-line answer
 * ("Downtime up 38% (212 to 293 min): Filler E-101 tripled after a PLC change on Dec 3 (rung 14, by J. Diaz).")
 * with each change and the records behind it. The server's fixed rule picks the changes and the drivers; AI may
 * only reword the card when a person asks, labelled "AI suggestion · needs review", with the rule's text kept.
 * Read-only toward PLCs, MES and CMMS: nothing here writes to a plant system.
 */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, cx } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getWhatChanged, phraseWhatChanged } from "./api";
import { DRIVER_LABEL, changeBadge, changeTone, dayLabel, driverHref, hasChange, listedChanges, weekLabel } from "./logic";
import type { WhatChanged, WhatChangedChange, WhatChangedPhrase } from "./types";

function Driver({ d, machineIds }: { d: WhatChangedChange["drivers"][number]; machineIds: Record<string, string> }) {
  const href = driverHref(d, machineIds);
  return (
    <li className="flex flex-col gap-0.5 py-1.5 sm:flex-row sm:items-baseline sm:gap-2">
      <span className="flex shrink-0 items-center gap-2">
        <Badge tone="info">{DRIVER_LABEL[d.kind]}</Badge>
        <span className="text-xs tabular-nums text-ink-muted">{dayLabel(d.day)}</span>
      </span>
      <span className="min-w-0 text-sm text-ink">
        {href ? <Link href={href} className="underline decoration-line-strong underline-offset-2 hover:text-accent-strong">{d.text}</Link> : d.text}
        {d.citations.length > 0 && <span className="ml-1 font-mono text-xs text-ink-muted">{d.citations.slice(0, 3).join(", ")}</span>}
      </span>
    </li>
  );
}

function ChangeRow({ c, machineIds, open }: { c: WhatChangedChange; machineIds: Record<string, string>; open: boolean }) {
  return (
    <li className="px-4 py-3">
      <details open={open}>
        <summary className="flex min-h-[40px] cursor-pointer list-none items-center gap-2 focus-visible:outline-2 focus-visible:outline-accent">
          <Badge tone={changeTone(c)}>{changeBadge(c)}</Badge>
          <span className="min-w-0 text-sm font-medium text-ink">{c.headline}</span>
        </summary>
        <div className="mt-2 space-y-2 pl-1">
          {c.drivers.length > 0 ? (
            <ul className="divide-y divide-line" aria-label={`Records behind: ${c.label}`}>
              {c.drivers.map((d) => <Driver key={`${d.kind}|${d.ref}`} d={d} machineIds={machineIds} />)}
            </ul>
          ) : (
            <p className="text-sm text-ink-muted">{c.no_driver}</p>
          )}
          <p className="text-xs text-ink-muted">Why this counts: {c.why_counted}</p>
        </div>
      </details>
    </li>
  );
}

function Phrase({ lineId, asOf }: { lineId: string; asOf?: string }) {
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<WhatChangedPhrase | null>(null);
  const [error, setError] = useState<unknown>(null);
  async function run() {
    setBusy(true); setError(null);
    try { setOut(await phraseWhatChanged(lineId, asOf)); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  if (error != null) return <ErrorNotice error={error} />;
  if (!out) return <Button size="sm" variant="ghost" className="min-h-11 md:min-h-0" onClick={run} disabled={busy}>{busy ? "Rewording…" : "Reword in plain words"}</Button>;
  const ai = out.ai_status === "ok";
  return (
    <div className="rounded-md border border-line bg-surface-sunken px-3 py-2" role="note" aria-label="Reworded card">
      <p className="text-xs font-medium text-ink-muted">{ai ? out.label : "Rule result · no AI wording"}</p>
      <p className="mt-1 text-sm text-ink">{out.text}</p>
      {!ai && <p className="mt-1 text-xs text-ink-faint">{out.ai_status === "not_configured" ? "No AI provider is set up: this is the rule's own text." : "The AI wording did not match the records, so the rule's text is shown."}</p>}
    </div>
  );
}

export function WhatChangedView({ data, lineId, asOf }: { data: WhatChanged; lineId: string; asOf?: string }) {
  const r = data.result;
  const changed = hasChange(data);
  const rows = listedChanges(data);
  return (
    <Card aria-label="What changed this week, and why">
      <CardHeader title="What changed this week, and why" subtitle={`${weekLabel(data)}. From ${data.stops_from_label}.`} />
      {data.empty ? <div className="px-4 py-3"><EmptyState title="No stops to compare" body={data.empty} /></div> : (
        <>
          <div className="space-y-2 border-b border-line px-4 py-3">
            <p className="text-xs font-medium text-ink-muted">{r.card.label}</p>
            <p className={cx("text-base text-ink", changed && "font-medium")}>{r.card.text}</p>
            {changed && <Phrase lineId={lineId} asOf={asOf} />}
          </div>
          {rows.length > 0 && (
            <ul className="divide-y divide-line" aria-label="Changes this week">
              {rows.map((c, n) => <ChangeRow key={c.key} c={c} machineIds={data.machine_ids} open={n === 0} />)}
            </ul>
          )}
          {r.changes.length > rows.length && <p className="px-4 pb-2 text-xs text-ink-muted">{r.changes.length - rows.length} more changes this week.</p>}
        </>
      )}
      <details className="border-t border-line px-4 py-2 text-xs text-ink-muted">
        <summary className="cursor-pointer py-1">How this is decided</summary>
        <p className="mt-1">{r.method_source}</p>
        <p className="mt-1">{r.stops_week} stops this week, {r.stops_baseline} in the {r.baseline.days} days before{r.excluded_missing_end ? `, ${r.excluded_missing_end} left out with no end time` : ""}.
          {" "}Records read: {data.sources.map((s) => `${s.label} (${s.rows})`).join(", ")}.</p>
        <p className="mt-1">{data.read_only_note}</p>
      </details>
    </Card>
  );
}

/** The cockpit card. Placement on the cockpit is an integration note (features/cockpit is another brief's). */
export function WhatChangedCard({ lineId, asOf }: { lineId: string; asOf?: string }) {
  const res = useLoad(() => getWhatChanged(lineId, asOf), [lineId, asOf]);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={3} label="Loading what changed this week" />;
  return <WhatChangedView data={res.data} lineId={lineId} asOf={asOf} />;
}
