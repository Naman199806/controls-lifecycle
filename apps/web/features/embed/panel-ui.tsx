"use client";
/** Chrome-free pieces for the embed panels: they sit in a 360-480 px CMMS side panel, a Teams tab or an HMI
 *  browser. Text carries every meaning; color only backs it up. View only: no control changes anything. */
import { BarePage } from "@/components/shell/bare-page";
import type { ReactNode } from "react";
import { cx } from "@/components/ui/primitives";

export function PanelShell({ children, label }: { children: ReactNode; label: string }) {
  return (
    <main data-bare-page aria-label={label} className="min-h-screen bg-canvas px-3 py-3 text-sm text-ink"><BarePage />
      <div className="mx-auto max-w-[720px] space-y-3">{children}</div>
    </main>
  );
}

export function PanelHeader({ title, sub, updated }: { title: string; sub: string; updated?: string }) {
  return (
    <header className="flex items-start justify-between gap-2">
      <div className="min-w-0">
        <p className="truncate text-xs text-ink-muted">{sub}</p>
        <h1 className="truncate text-lg font-semibold leading-tight text-ink">{title}</h1>
      </div>
      <div className="flex shrink-0 flex-col items-end gap-1">
        <span className="rounded border border-line-strong px-1.5 py-0.5 text-xs font-medium text-ink-muted">View only</span>
        {updated && <span className="text-xs text-ink-faint">Updated {updated}</span>}
      </div>
    </header>
  );
}

export function Block({ title, count, tone, children }: { title: string; count?: number; tone?: "danger"; children: ReactNode }) {
  return (
    <section aria-label={title} className={cx("rounded-lg border bg-surface shadow-card", tone === "danger" ? "border-danger" : "border-line")}>
      <h2 className={cx("flex items-center justify-between border-b px-3 py-2 text-sm font-semibold",
        tone === "danger" ? "border-danger/40 bg-danger-soft text-danger" : "border-line text-ink")}>
        <span>{title}</span>
        {count !== undefined && <span className="tabular-nums">{count}</span>}
      </h2>
      <div className="px-3 py-2">{children}</div>
    </section>
  );
}

export function Cite({ children }: { children: ReactNode }) {
  return <p className="mt-1 text-xs text-ink-muted"><span className="font-medium text-ink">Source:</span> {children}</p>;
}

export function Footnote() {
  return (
    <p className="pt-1 text-xs leading-snug text-ink-faint">
      From your plant&apos;s records in Racklore, with sources. Read only: this panel changes nothing in the CMMS, PLC or MES.
    </p>
  );
}

export function PanelMessage({ title, body }: { title: string; body: string }) {
  return (
    <main data-bare-page className="flex min-h-screen items-center justify-center bg-canvas p-4 text-center"><BarePage />
      <div className="max-w-sm space-y-2">
        <h1 className="text-base font-semibold text-ink">{title}</h1>
        <p className="text-sm text-ink-muted">{body}</p>
      </div>
    </main>
  );
}
