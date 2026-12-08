"use client";
import { useEffect, useState } from "react";
import { Badge, Card, cx } from "@/components/ui/primitives";
import { photoObjectUrl } from "./api";
import { EVENT_FILTERS, RESULT_STYLE, eventDetail, filterEvents, formatDuration, type EventFilter } from "./logic";
import type { IncidentEvent } from "./types";

function time(ts: string): string {
  return new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function day(ts: string): string {
  return new Date(ts).toLocaleDateString([], { day: "numeric", month: "short" });
}

function Photo({ incidentId, e }: { incidentId: string; e: IncidentEvent }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    photoObjectUrl(incidentId, e).then((u) => { if (live) { setUrl(u); setFailed(!u); } }, () => live && setFailed(true));
    return () => { live = false; };
  }, [incidentId, e]);
  if (failed) return <p className="text-xs text-ink-faint">Photo not available</p>;
  if (!url) return <p className="text-xs text-ink-faint">Loading photo…</p>;
  // eslint-disable-next-line @next/next/no-img-element -- a private blob URL, not an optimisable asset
  return <img src={url} alt={e.text || "Photo from the floor"} className="mt-2 max-h-56 rounded-md border border-line object-contain" />;
}

export function Timeline({ incidentId, events, labels, readOnly, onCorrect, onMakeAction }: {
  incidentId: string;
  events: IncidentEvent[];
  labels: Map<string, string>;
  readOnly: boolean;
  onCorrect: (e: IncidentEvent) => void;
  onMakeAction: (e: IncidentEvent) => void;
}) {
  const [filter, setFilter] = useState<EventFilter>("all");
  const shown = filterEvents(events, filter);
  return (
    <Card aria-label="Timeline">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
        <h2 className="text-sm font-semibold text-ink">Timeline</h2>
        <div role="group" aria-label="Filter by type" className="flex flex-wrap gap-1">
          {EVENT_FILTERS.map((f) => (
            <button key={f.key} type="button" aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}
              className={cx("h-8 rounded-md px-2.5 text-xs font-medium focus:outline-none focus:ring-2 focus:ring-accent",
                filter === f.key ? "bg-accent-soft text-accent-strong" : "text-ink-muted hover:bg-surface-sunken")}>
              {f.label}
            </button>
          ))}
        </div>
      </div>
      {shown.length === 0 ? (
        <p className="px-4 py-6 text-sm text-ink-muted">Nothing of this type logged yet.</p>
      ) : (
        <ol className="divide-y divide-line">
          {shown.map((e, i) => {
            const d = day(e.ts);
            const newDay = i === 0 || day(shown[i - 1].ts) !== d;
            const detail = eventDetail(e);
            const res = e.result ? RESULT_STYLE[e.result] : null;
            const struck = Boolean(e.superseded_by);
            return (
              <li key={e.id} id={`event-${e.id}`} className={cx("px-4 py-3", e.kind === "status_change" && "bg-surface-sunken")}>
                {newDay && <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-faint">{d}</p>}
                <div className="flex gap-3">
                  <div className="w-[4.75rem] shrink-0 text-right">
                    <p className="whitespace-nowrap text-sm font-semibold tabular-nums text-ink">{time(e.ts)}</p>
                    {filter === "all" && e.gap_seconds != null && e.gap_seconds >= 60 && (
                      <p className="text-[11px] tabular-nums text-ink-faint" title="Time since the previous event">+{formatDuration(e.gap_seconds)}</p>
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-[11px] text-ink-faint">{labels.get(e.id)}</span>
                      <Badge tone={e.kind === "handover" ? "accent" : e.kind === "ai_suggestion" ? "info" : "neutral"}>{e.kind_label}</Badge>
                      {res && <Badge tone={res.tone}><span aria-hidden className="mr-1">{res.glyph}</span>{res.label}</Badge>}
                      {e.backdated && <Badge tone="info">Backdated</Badge>}
                      {e.corrects && <Badge tone="neutral">Correction of {labels.get(e.corrects) ?? "an entry"}</Badge>}
                      {struck && <Badge tone="neutral">Corrected by {labels.get(e.superseded_by!) ?? "a later entry"}</Badge>}
                    </div>
                    {e.text && <p className={cx("mt-1 whitespace-pre-line text-sm text-ink", struck && "text-ink-muted line-through")}>{e.text}</p>}
                    {detail && <p className={cx("mt-0.5 text-sm font-semibold text-ink", e.kind === "part_used" && "font-mono")}>{detail}</p>}
                    {e.kind === "photo" && <Photo incidentId={incidentId} e={e} />}
                    {e.backdated && e.backdate_reason && <p className="mt-0.5 text-xs text-ink-muted">Earlier time because: {e.backdate_reason}</p>}
                    <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-faint">
                      <span>{e.mine ? "You" : e.author_name ?? (e.kind === "status_change" ? "System" : "Someone")}</span>
                      {e.backdated && <span>logged {time(e.created_at)}</span>}
                      {!readOnly && e.kind !== "status_change" && !struck && (
                        <>
                          <button type="button" className="font-medium text-ink-muted underline underline-offset-2" onClick={() => onCorrect(e)}>Correct</button>
                          <button type="button" className="font-medium text-ink-muted underline underline-offset-2" onClick={() => onMakeAction(e)}>Make action item</button>
                        </>
                      )}
                    </div>
                  </div>
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </Card>
  );
}
