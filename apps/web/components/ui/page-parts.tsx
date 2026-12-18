/**
 * Tidy page pieces (brief 143). Every page in docs/page-audit.md is built from these, in this order:
 *   PageQuestion (the question the page answers, plus the one primary action)
 *   Answer       (the answer in one sentence, with its unit and period)
 *   KeyNumbers   (at most three KeyNumber tiles above the fold)
 *   the main list
 *   Details      (everything else, collapsed under "Show details")
 * See docs/design-system.md › "Tidy pages". Server-safe: no hooks.
 */
import type { ReactNode } from "react";
import { cx } from "./primitives";

/** The page header as a question: "How is Filler line 1 doing this week?". One primary action; the rest in a menu. */
export function PageQuestion({ question, context, note, action, secondary }: {
  /** The one question this page answers, in the person's words. Rendered as the page's h1. */
  question: ReactNode;
  /** A short line above the question: what the page is about (a line, a machine). */
  context?: ReactNode;
  /** One short line under the question, only when the question alone is not enough. */
  note?: ReactNode;
  /** The one primary action. */
  action?: ReactNode;
  /** Secondary actions, usually one Menu. */
  secondary?: ReactNode;
}) {
  return (
    <header className="mb-4 flex flex-wrap items-end justify-between gap-3" data-page-question>
      <div className="min-w-0">
        {context && <div className="mb-1 text-xs text-ink-muted">{context}</div>}
        <h1 className="text-xl font-semibold tracking-tight text-ink">{question}</h1>
        {note && <p className="mt-1 max-w-2xl text-sm text-ink-muted">{note}</p>}
      </div>
      {(action || secondary) && <div className="flex flex-wrap items-center gap-2">{secondary}{action}</div>}
    </header>
  );
}

const ANSWER_TONE = { neutral: "border-line", good: "border-success", bad: "border-danger", warn: "border-accent" } as const;

/** The answer to the page's question, first on screen: one sentence or one number, with its unit and period. */
export function Answer({ children, tone = "neutral", source }: { children: ReactNode; tone?: keyof typeof ANSWER_TONE; source?: ReactNode }) {
  return (
    <div role="status" aria-live="polite" data-answer className={cx("mb-4 border-l-4 bg-surface px-4 py-3 shadow-card rounded-r-lg", ANSWER_TONE[tone])}>
      <p className="text-base font-medium text-ink md:text-lg">{children}</p>
      {source && <p className="mt-1 text-xs text-ink-muted">{source}</p>}
    </div>
  );
}

/** At most three of these above the fold. A number always has its unit and the period it covers. */
export function KeyNumber({ label, value, unit, period, change, tone }: {
  label: ReactNode;
  value: ReactNode;
  /** "min", "stops", "%": shown next to the value. */
  unit?: ReactNode;
  /** "this week", "last 30 days". */
  period?: ReactNode;
  /** One line comparing to the baseline: "down from 386 min". */
  change?: ReactNode;
  tone?: "good" | "bad";
}) {
  return (
    <div className="rounded-lg border border-line bg-surface px-4 py-3 shadow-card" data-key-number>
      <div className="text-xs font-medium text-ink-muted">{label}{period && <span className="text-ink-faint"> · {period}</span>}</div>
      <div className="mt-1 flex items-baseline gap-1">
        <span className="text-2xl font-semibold tabular-nums text-ink">{value}</span>
        {unit && <span className="text-sm text-ink-muted">{unit}</span>}
      </div>
      {change && <div className={cx("mt-0.5 text-xs", tone === "good" ? "text-success" : tone === "bad" ? "text-danger" : "text-ink-muted")}>{change}</div>}
    </div>
  );
}

/** A row of KeyNumber tiles. More than three is a layout bug: the extra ones are not rendered. */
export function KeyNumbers({ children, label = "Key numbers" }: { children: ReactNode[]; label?: string }) {
  const shown = children.filter(Boolean).slice(0, 3);
  return <section aria-label={label} className="mb-5 grid gap-3 sm:grid-cols-3">{shown}</section>;
}

/** "Show details": everything that is not the answer, the key numbers or the main list. Closed by default. */
export function Details({ children, summary = "Show details", hint, open, className }: {
  children: ReactNode; summary?: string; hint?: ReactNode; open?: boolean; className?: string;
}) {
  return (
    <details className={cx("group rounded-lg border border-line bg-surface shadow-card", className)} open={open} data-details>
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 px-4 py-2 text-sm font-medium text-ink hover:bg-surface-sunken focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent [&::-webkit-details-marker]:hidden">
        <svg viewBox="0 0 16 16" aria-hidden className="size-3.5 shrink-0 text-ink-muted transition-transform group-open:rotate-90" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round"><path d="M6 4l4 4-4 4" /></svg>
        <span>{summary}</span>
        {hint && <span className="text-xs font-normal text-ink-muted">{hint}</span>}
      </summary>
      <div className="space-y-4 border-t border-line px-4 py-4">{children}</div>
    </details>
  );
}

/** A filter chip (Work list: open, mine, this week). A toggle button with aria-pressed. */
export function Chip({ on, onClick, children, count }: { on: boolean; onClick: () => void; children: ReactNode; count?: number | null }) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick}
      className={cx("inline-flex h-10 shrink-0 items-center gap-1.5 rounded-full border px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-8",
        on ? "border-accent bg-accent-soft font-medium text-ink" : "border-line bg-surface text-ink-muted hover:border-line-strong hover:text-ink")}>
      {children}
      {count != null && <span className="tabular-nums text-xs text-ink-muted">{count}</span>}
    </button>
  );
}

/** Status dot with its words beside it (colour is never the only signal). */
export type DotState = "running" | "stopped" | "idle" | "unknown";
const DOT: Record<DotState, string> = { running: "bg-status-running", stopped: "bg-status-stopped", idle: "bg-status-idle", unknown: "bg-status-unknown" };
export function StatusDot({ state, label }: { state: DotState; label?: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span aria-hidden className={cx("size-2.5 shrink-0 rounded-full", DOT[state])} />
      {label != null && <span>{label}</span>}
    </span>
  );
}

/** A metric with its unit, period and trend: the shared tile for KPIs outside the three-tile fold (brief 248). */
export function MetricCard({ label, value, unit, period, trend, state }: {
  label: ReactNode; value: ReactNode; unit?: ReactNode; period?: ReactNode;
  /** One line comparing to the baseline: "down from 386 min". Words, not just an arrow. */
  trend?: ReactNode;
  /** The andon stripe: only for a real machine or line state. */
  state?: "running" | "warning" | "stopped";
}) {
  return (
    <div className={cx("rounded-lg border border-line bg-surface px-4 py-3 shadow-card", state && `andon andon-${state === "running" ? "run" : state === "warning" ? "warn" : "stop"}`)} data-metric-card>
      <div className="text-xs font-medium text-ink-muted">{label}{period && <span> · {period}</span>}</div>
      <div className="mt-1 flex items-baseline gap-1">
        <span className="text-2xl font-semibold tabular-nums text-ink">{value}</span>
        {unit && <span className="text-sm text-ink-muted">{unit}</span>}
      </div>
      {trend && <div className="mt-0.5 text-xs text-ink-muted">{trend}</div>}
    </div>
  );
}

/** The one next step on a page that has finished its job: what to do now, and why, in one sentence. */
export function NextStep({ title, why, action }: { title: ReactNode; why?: ReactNode; action: ReactNode }) {
  return (
    <aside aria-label="Next step" data-next-step className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-surface-sunken px-4 py-3">
      <div className="min-w-0">
        <p className="text-sm font-semibold text-ink">{title}</p>
        {why && <p className="mt-0.5 text-sm text-ink-muted">{why}</p>}
      </div>
      <div className="flex shrink-0 items-center gap-2">{action}</div>
    </aside>
  );
}
