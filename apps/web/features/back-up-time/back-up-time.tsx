"use client";
/** Expected back-up time (brief 152): the moment a stop starts, say when the line usually runs again, from the
 *  line's own past stops. The number comes from a fixed rule on the server (rules.back_up_time); this only shows
 *  it, the labelled fallback, and every past stop it used. Read-only toward plant systems.
 *
 *  <BackUpTime query={{ incidentId }} />                     the card (incident page, open-stop card)
 *  <BackUpTime query={{ lineId, machineId, faultCode }} variant="line" />   one line (troubleshoot header, digest)
 *  <BackUpTimeView estimate={e} />                           the same, for an estimate already loaded */
import Link from "next/link";
import { useEffect, useId, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, cx, Skeleton } from "@/components/ui/primitives";
import { getBackUpTime } from "./api";
import {
  barPercent, fixText, formatMinutes, formatStopDate, hasNumber, headline, stopMeta, upperSentence,
} from "./logic";
import type { BackUpTimeEstimate, BackUpTimeQuery, BackUpTimeStop } from "./types";

type Variant = "card" | "line";

function queryKey(q: BackUpTimeQuery): string {
  return "incidentId" in q ? `i:${q.incidentId}` : `l:${q.lineId}|${q.machineId ?? ""}|${q.faultCode ?? ""}|${q.at ?? ""}`;
}

export function BackUpTime({ query, variant = "card", className }: { query: BackUpTimeQuery; variant?: Variant; className?: string }) {
  const key = queryKey(query);
  const [state, setState] = useState<{ key: string; estimate?: BackUpTimeEstimate; error?: unknown } | null>(null);

  useEffect(() => {
    let live = true;
    getBackUpTime(query).then(
      (estimate) => { if (live) setState({ key, estimate }); },
      (error: unknown) => { if (live) setState({ key, error }); },
    );
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the key covers every field of the query
  }, [key]);

  const current = state?.key === key ? state : null;
  if (!current) return <BackUpTimeLoading variant={variant} className={className} />;
  if (current.error !== undefined) {
    return variant === "line"
      ? <p className={cx("text-sm text-ink-muted", className)}>Back-up time could not be loaded.</p>
      : <ErrorNotice error={current.error} className={className} />;
  }
  return <BackUpTimeView estimate={current.estimate!} variant={variant} className={className} />;
}

export function BackUpTimeLoading({ variant = "card", className }: { variant?: Variant; className?: string }) {
  if (variant === "line") return <Skeleton className={cx("h-5 w-56", className)} />;
  return (
    <Card className={cx("px-4 py-3", className)} aria-busy="true" aria-label="Loading expected back-up time">
      <Skeleton className="h-4 w-40" />
      <Skeleton className="mt-3 h-7 w-32" />
      <Skeleton className="mt-2 h-4 w-full max-w-md" />
      <Skeleton className="mt-4 h-3 w-full" />
    </Card>
  );
}

export function BackUpTimeView({ estimate: e, variant = "card", className }: { estimate: BackUpTimeEstimate; variant?: Variant; className?: string }) {
  return variant === "line" ? <LineView e={e} className={className} /> : <CardView e={e} className={className} />;
}

/* ---------- one line: troubleshoot header, open-stop card, phone digest ---------- */

function LineView({ e, className }: { e: BackUpTimeEstimate; className?: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <div className={cx("text-sm", className)}>
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="text-ink-muted">Expected back-up:</span>
        <span className="font-semibold tabular-nums text-ink">{headline(e)}</span>
        {hasNumber(e) && (
          <span className="tabular-nums text-ink-muted">
            ({e.count} past stops; {upperSentence(e)?.replace(" stops like this were running again", "")}{e.basis !== "machine_fault" ? ` · ${e.basis_label.toLowerCase()}` : ""})
          </span>
        )}
        {e.stops.length > 0 && (
          <button type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)}
            className="min-h-10 rounded-md px-1 font-medium text-accent-strong underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-accent md:min-h-0">
            {open ? "Hide past stops" : "Why"}
          </button>
        )}
      </p>
      {open && <div id={id} className="mt-2"><PastStops e={e} /></div>}
    </div>
  );
}

/* ---------- the card: incident page, open-stop card ---------- */

function CardView({ e, className }: { e: BackUpTimeEstimate; className?: string }) {
  const [open, setOpen] = useState(false);
  const [howOpen, setHowOpen] = useState(false);
  const listId = useId();
  const howId = useId();
  const number = hasNumber(e);
  return (
    <Card className={className} aria-label="Expected back-up time">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-ink">Expected back-up time</h2>
          <p className="mt-0.5 text-xs text-ink-muted">
            {[e.machine, e.fault_code].filter(Boolean).join(" · ") || "This line"} · from this line&apos;s own past stops
          </p>
        </div>
        <Badge tone="info">{e.trust_label}</Badge>
      </div>

      <div className="px-4 py-3">
        {number ? (
          <>
            <p className="text-2xl font-semibold tabular-nums text-ink">{headline(e)}</p>
            <p className="mt-1 text-sm text-ink">{upperSentence(e)}, from {e.count} past {e.count === 1 ? "stop" : "stops"}.</p>
            <RangeBar e={e} />
          </>
        ) : (
          <>
            <p className="text-lg font-semibold text-ink">{e.sentence}</p>
            <p className="mt-1 max-w-prose text-sm text-ink-muted">
              No number until this line has at least 3 closed stops to learn from. Each stop closed here, or each
              breakdown work order imported, adds to it.
            </p>
          </>
        )}

        <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-xs">
          <div className="flex gap-1"><dt className="text-ink-muted">Based on:</dt><dd className="font-medium text-ink">{e.basis_label}</dd></div>
          {e.source_label && <div className="flex gap-1"><dt className="text-ink-muted">History:</dt><dd className="font-medium text-ink">{e.source_label}</dd></div>}
          <div className="flex gap-1"><dt className="text-ink-muted">Source:</dt><dd className="text-ink">{e.source_cited}</dd></div>
        </dl>

        {e.notes.length > 0 && (
          <ul className="mt-3 space-y-1 text-xs text-ink-muted">
            {e.notes.map((n) => <li key={n} className="flex gap-1.5"><span aria-hidden>·</span><span>{n}</span></li>)}
          </ul>
        )}

        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1">
          {e.stops.length > 0 && (
            <button type="button" aria-expanded={open} aria-controls={listId} onClick={() => setOpen((o) => !o)}
              className="min-h-10 rounded-md text-sm font-medium text-accent-strong underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-accent md:min-h-8">
              {open ? "Hide the past stops" : `Show the ${e.stops.length} past stops used`}
            </button>
          )}
          <button type="button" aria-expanded={howOpen} aria-controls={howId} onClick={() => setHowOpen((o) => !o)}
            className="min-h-10 rounded-md text-sm text-ink-muted underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-accent md:min-h-8">
            How this is worked out
          </button>
        </div>

        {howOpen && (
          <div id={howId} className="mt-2 rounded-md bg-surface-sunken px-3 py-2 text-xs text-ink-muted">
            <p>{e.method}</p>
            {e.tried.length > 0 && (
              <p className="mt-1">
                Checked: {e.tried.map((t) => `${labelFor(t.basis)} in ${t.source === "stop_log" ? "the stop log" : "work orders"} (${t.count})`).join("; ")}.
              </p>
            )}
            <p className="mt-1 font-mono">{e.rule} · {e.method_version}</p>
          </div>
        )}
      </div>

      {open && <div id={listId} className="border-t border-line px-4 py-3"><PastStops e={e} /></div>}
    </Card>
  );
}

function labelFor(basis: string): string {
  return basis === "machine_fault" ? "same machine and fault" : basis === "line_fault" ? "same fault, any machine"
    : basis === "line_any" ? "any stop of the line" : "same machine, any fault";
}

/** The middle half of past stops as a band on a 0..longest scale, with the median marked. */
function RangeBar({ e }: { e: BackUpTimeEstimate }) {
  const lo = barPercent(e.p25_minutes!, e.stops), hi = barPercent(e.p75_minutes!, e.stops);
  const mid = barPercent(e.median_minutes!, e.stops);
  const longest = Math.max(...e.stops.map((s) => s.minutes));
  return (
    <div className="mt-3" aria-hidden>
      <div className="relative h-2 rounded-full bg-surface-sunken">
        <div className="absolute inset-y-0 rounded-full bg-accent-soft" style={{ left: `${lo}%`, width: `${Math.max(hi - lo, 1)}%` }} />
        <div className="absolute -top-1 h-4 w-0.5 rounded bg-accent" style={{ left: `${mid}%` }} />
      </div>
      <div className="mt-1 flex justify-between text-[11px] tabular-nums text-ink-faint">
        <span>0</span><span>Longest: {formatMinutes(longest)}</span>
      </div>
    </div>
  );
}

function PastStops({ e }: { e: BackUpTimeEstimate }) {
  return (
    <div>
      <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Past stops used, newest first</h3>
      <ul className="mt-2 divide-y divide-line">
        {e.stops.map((s) => <PastStopRow key={s.ref} s={s} all={e.stops} />)}
      </ul>
    </div>
  );
}

function PastStopRow({ s, all }: { s: BackUpTimeStop; all: BackUpTimeStop[] }) {
  return (
    <li className="py-2 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="tabular-nums text-ink-muted sm:w-24 sm:shrink-0">{formatStopDate(s.started_at)}</span>
        <span className="whitespace-nowrap font-semibold tabular-nums text-ink">{formatMinutes(s.minutes)}</span>
        <span className="hidden h-1.5 w-16 rounded-full bg-surface-sunken sm:block" aria-hidden>
          <span className={cx("block h-full rounded-full", s.outlier ? "bg-danger" : "bg-ink-faint")} style={{ width: `${barPercent(s.minutes, all)}%` }} />
        </span>
        {s.outlier && <Badge tone="danger">Far from the rest</Badge>}
      </div>
      <p className={cx("mt-0.5", s.fixed_by ? "text-ink" : "text-ink-faint")}>
        <span className="text-ink-muted">Fixed by: </span>{fixText(s)}
      </p>
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <p className="text-xs text-ink-faint">{stopMeta(s)}</p>
        {s.link && (
          <Link href={s.link} className="inline-flex min-h-10 items-center font-medium text-accent-strong underline-offset-2 hover:underline md:min-h-0">
            Open record
          </Link>
        )}
      </div>
    </li>
  );
}
