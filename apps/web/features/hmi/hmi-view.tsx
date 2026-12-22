"use client";
/** The lineside HMI screen: full-screen, high contrast, large type, view only (no control changes anything).
 *  Works at 800×480 and 1280×800. Shows the current fault, what it means, first checks, the manual page, spares
 *  on the shelf, "seen before" and the open incident with a QR code to continue on a phone. */
import { BarePage } from "@/components/shell/bare-page";
import { useEffect, useState } from "react";
import { cx } from "@/components/ui/primitives";
import { HMI_STATE, durationSince, headline, isStale, qrPath, seenBeforeText, shelfText, stateKey } from "./logic";
import type { HmiView } from "./types";

function useNow(ms = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

export function QrCode({ rows, label, className }: { rows: string[]; label: string; className?: string }) {
  const { d, size } = qrPath(rows);
  return (
    <svg role="img" aria-label={label} viewBox={`0 0 ${size} ${size}`} shapeRendering="crispEdges"
      className={cx("block rounded-md bg-surface", className)}>
      <title>{label}</title>
      <path d={d} className="fill-ink" />
    </svg>
  );
}

function Panel({ title, children, className }: { title: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={cx("min-w-0 rounded-lg bg-sidebar-active px-4 py-3 [@media(max-height:560px)]:px-3 [@media(max-height:560px)]:py-2", className)} aria-label={title}>
      <h2 className="text-sm font-semibold text-sidebar-ink [@media(max-height:560px)]:text-xs">{title}</h2>
      <div className="mt-1.5">{children}</div>
    </section>
  );
}

export function HmiScreen({ view, updatedAt, error }: { view: HmiView | null; updatedAt: number | null; error: unknown }) {
  const now = useNow();
  if (!view) {
    return (
      <Shell>
        <p className="m-auto text-3xl font-semibold" aria-live="polite">
          {error ? "Cannot reach Racklore. Retrying every 5 s." : "Loading…"}
        </p>
      </Shell>
    );
  }
  const key = stateKey(view.state);
  const st = HMI_STATE[key];
  const since = durationSince(view.state_since, now);
  const stale = isStale(updatedAt, now);
  const fault = view.faults[0];
  const seen = seenBeforeText(view.seen_before, now);
  const inc = view.open_incident;
  const down = key === "faulted" || key === "stopped";

  return (
    <Shell>
      <header className="flex items-baseline justify-between gap-4 px-4 pt-3 [@media(max-height:560px)]:pt-2">
        <div className="min-w-0">
          <h1 className="truncate text-2xl font-bold leading-tight lg:text-3xl [@media(max-height:560px)]:text-xl">{view.machine_name}</h1>
          {view.line_name && <p className="truncate text-base text-sidebar-ink [@media(max-height:560px)]:text-sm">{view.line_name}</p>}
        </div>
        <div className="shrink-0 text-right text-sm text-sidebar-ink" aria-live="polite">
          {stale ? (
            <span className="rounded bg-status-eol px-2 py-1 font-semibold text-surface">
              ▲ Not updated since {updatedAt ? new Date(updatedAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "start"}
            </span>
          ) : (
            <span>Live · {new Date(updatedAt ?? now).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span>
          )}
          <span className="ml-3 rounded border border-sidebar-ink/40 px-1.5 py-0.5 text-xs">View only</span>
        </div>
      </header>

      <div role="status" className={cx("mx-4 mt-2 flex items-center justify-between gap-4 rounded-lg px-4 py-2.5 [@media(max-height:560px)]:py-1.5", st.banner)}>
        <p className="min-w-0 text-[clamp(1.5rem,4.2vw,3rem)] font-bold leading-tight">
          <span aria-hidden className="mr-2">{st.glyph}</span>{headline(view)}
        </p>
        {since && <p className="shrink-0 text-xl font-semibold tabular-nums lg:text-2xl">for {since}</p>}
      </div>

      {down ? (
        <div className="grid min-h-0 flex-1 grid-cols-[3fr_2fr] gap-3 p-4 pt-3 [@media(max-height:560px)]:gap-2 [@media(max-height:560px)]:p-3 [@media(max-height:560px)]:pt-2">
          <div className="flex min-h-0 flex-col gap-3">
            <Panel title="What it means" className="flex-1">
              {fault ? (
                <>
                  <p className="text-xl font-semibold leading-snug lg:text-2xl">{fault.meaning ?? view.alarm_text}</p>
                  {fault.first_checks.length > 0 && (
                    <>
                      <h3 className="mt-3 text-sm font-semibold text-sidebar-ink">First checks</h3>
                      <ol className="mt-1 list-decimal space-y-1 pl-6 text-lg leading-snug lg:text-xl">
                        {fault.first_checks.slice(0, 3).map((c) => <li key={c}>{c}</li>)}
                      </ol>
                    </>
                  )}
                  {fault.manual && (
                    <p className="mt-3 text-base text-sidebar-ink">
                      Manual: <span className="font-semibold text-surface">{fault.manual}</span>
                      {fault.page != null && <>, page <span className="font-semibold text-surface">{fault.page}</span></>}
                    </p>
                  )}
                </>
              ) : (
                <p className="text-xl leading-snug">{view.notes[0] ?? "No confirmed entry for this fault code yet."}</p>
              )}
            </Panel>
          </div>
          <div className="flex min-h-0 flex-col gap-3 [@media(max-height:560px)]:gap-2">
            <Panel title="Spare on the shelf">
              {view.spares.length ? view.spares.slice(0, 2).map((s) => (
                <div key={s.catalog_number} className="text-lg leading-snug">
                  <span className="font-mono font-semibold">{s.catalog_number}</span>
                  <span className={cx("ml-2 font-semibold", s.on_shelf > 0 ? "text-success-soft" : "text-danger-soft")}>
                    {s.on_shelf > 0 ? "●" : "■"} {shelfText(s.on_shelf)}
                  </span>
                  {s.locations[0] && <div className="truncate text-base text-sidebar-ink">{s.locations[0]}</div>}
                </div>
              )) : <p className="text-base text-sidebar-ink">No part named for this fault.</p>}
            </Panel>
            {inc && (
              <Panel title="Open incident">
                <div className="flex items-start gap-3">
                  {inc.qr && <QrCode rows={inc.qr} label="Scan to continue this incident on a phone" className="h-28 w-28 shrink-0 lg:h-36 lg:w-36 [@media(max-height:560px)]:h-24 [@media(max-height:560px)]:w-24" />}
                  <div className="min-w-0">
                    <p className="text-lg font-semibold leading-snug">{inc.title}</p>
                    <p className="mt-1 text-base text-sidebar-ink">{inc.qr ? "Scan to add what you checked." : "Open Racklore on a phone to add what you checked."}</p>
                  </div>
                </div>
              </Panel>
            )}
            {seen && (
              <Panel title="Seen before" className="flex-1">
                <p className="text-lg leading-snug [@media(max-height:560px)]:text-base">{seen}</p>
                {view.seen_before?.fixes[0] && <p className="mt-1 text-base text-sidebar-ink [@media(max-height:560px)]:hidden">Fixed by: {view.seen_before.fixes[0]}</p>}
              </Panel>
            )}
          </div>
        </div>
      ) : (
        <div className="flex flex-1 items-center justify-center p-6">
          <p className="text-2xl text-sidebar-ink">{key === "unknown" ? "Waiting for the machine's live data." : "No active fault."}</p>
        </div>
      )}
    </Shell>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <main data-bare-page className="fixed inset-0 z-50 flex flex-col overflow-hidden bg-sidebar text-surface"><BarePage />
      {children}
    </main>
  );
}
