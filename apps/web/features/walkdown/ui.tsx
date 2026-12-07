/**
 * Small pieces the walkdown screens share. Candidates for components/ui
 * (listed under "Promote to components/ui" in the PR).
 */
import Link from "next/link";
import type { ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import type { DeviceState } from "./logic";

/** Full-width tap row for one-handed lists (56px tall). */
export function TapRow({ href, onClick, title, meta, right }:
  { href?: string; onClick?: () => void; title: ReactNode; meta?: ReactNode; right?: ReactNode }) {
  const cls = "flex min-h-14 w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-surface-sunken focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent";
  const body = (
    <>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[15px] font-medium text-ink">{title}</span>
        {meta && <span className="mt-0.5 block truncate text-xs text-ink-muted">{meta}</span>}
      </span>
      {right}
      <Chevron />
    </>
  );
  return href ? <Link href={href} className={cls}>{body}</Link> : <button type="button" onClick={onClick} className={cls}>{body}</button>;
}

export function TapList({ children, label }: { children: ReactNode; label: string }) {
  return <ul aria-label={label} className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-surface shadow-card">{children}</ul>;
}

export function Chevron({ left = false }: { left?: boolean }) {
  return (
    <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.75" className="size-4 shrink-0 text-ink-faint">
      <path d={left ? "M10 3.5L5.5 8l4.5 4.5" : "M6 3.5L10.5 8 6 12.5"} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/** Progress bar with its numbers in text (color is never the only signal). */
export function ProgressBar({ checked, total, label }: { checked: number; total: number; label: string }) {
  const pct = total ? Math.round((checked / total) * 100) : 0;
  return (
    <div>
      <div className="mb-1 flex items-baseline justify-between text-xs">
        <span className="font-medium text-ink">{label}</span>
        <span className="tabular-nums text-ink-muted">{checked} of {total} checked · {pct}%</span>
      </div>
      <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={total} aria-valuenow={checked}
        className="h-2 overflow-hidden rounded-full bg-surface-sunken">
        <div className={cx("h-full rounded-full", pct === 100 ? "bg-success" : "bg-accent")} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

const STATE_CLS: Record<DeviceState, string> = {
  unchecked: "bg-surface-sunken text-ink-muted",
  confirmed: "bg-success-soft text-success",
  wrong_part: "bg-info-soft text-info",
  missing: "bg-danger-soft text-danger",
};

export function StateBadge({ state, label }: { state: DeviceState; label: string }) {
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium", STATE_CLS[state])}>
      <span aria-hidden className="size-1.5 rounded-full bg-current" />
      {label}
    </span>
  );
}

/** Big one-handed action button (56px). */
export function BigButton({ tone = "secondary", className, ...rest }:
  React.ComponentProps<"button"> & { tone?: "primary" | "secondary" | "danger" | "warn" }) {
  return (
    <button type="button" {...rest} className={cx(
      "inline-flex min-h-14 w-full items-center justify-center gap-2 rounded-lg border px-3 text-base font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
      tone === "primary" && "border-transparent bg-accent text-accent-ink hover:bg-accent-strong hover:text-white",
      tone === "secondary" && "border-line-strong bg-surface text-ink hover:bg-surface-sunken",
      tone === "danger" && "border-danger/40 bg-surface text-danger hover:bg-danger-soft",
      tone === "warn" && "border-info/40 bg-surface text-info hover:bg-info-soft",
      className,
    )} />
  );
}

/** Small "From PLC file" / "Seen in walkdown" provenance tag. */
export function SourceTag({ kind }: { kind: "plc" | "walkdown" }) {
  return (
    <span className="text-[11px] font-semibold uppercase tracking-wide text-ink-muted">
      {kind === "plc" ? "From PLC file" : "Seen in walkdown"}
    </span>
  );
}
