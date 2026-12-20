"use client";
import { Button, cx } from "@/components/ui/primitives";
import { API_CONFIGURED } from "@/lib/api";
import { DEMO_TOUR_NAME } from "./demo-steps";
import { TOUR_NAME } from "./steps";
import { useTour } from "./tour-provider";

/** The first-day tour (brief 176) is offered to everyone, in sample mode and with a real API; the sidebar entry reopens it. */
export const TOUR_OFFERED = true;

/** "Take the tour" on the dashboard header. */
export function TakeTourButton({ className }: { className?: string }) {
  const { start, running } = useTour();
  if (!TOUR_OFFERED) return null;
  return <Button size="sm" onClick={() => start()} disabled={running} className={className} title={TOUR_NAME}>Take the tour</Button>;
}

/** Sidebar entry, styled like a nav item. A dot marks it until the tour has been seen. */
export function SidebarTourButton({ onClick }: { onClick?: () => void }) {
  const { start, running, seen } = useTour();
  if (!TOUR_OFFERED) return null;
  return (
    <div className="px-3">
      <button type="button" disabled={running} onClick={() => { onClick?.(); start(); }}
        className={cx("flex h-10 w-full items-center gap-3 rounded-md px-3 text-left text-sm text-sidebar-ink transition-colors md:h-9",
          "hover:bg-sidebar-active/60 hover:text-white disabled:opacity-60")}>
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth={1.4} strokeLinecap="round" strokeLinejoin="round"
          aria-hidden className="size-4 shrink-0 text-sidebar-ink/80">
          <path d="M8 14.5a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM6.5 5.5l4 2.5-4 2.5z" />
        </svg>
        <span className="flex-1">Take the tour</span>
        {!seen && <span className="size-2 rounded-full bg-accent"><span className="sr-only">New</span></span>}
      </button>
      {!API_CONFIGURED && (
        <button type="button" disabled={running} onClick={() => { onClick?.(); start("demo"); }}
          className="mt-1 flex h-10 w-full items-center gap-3 rounded-md px-3 text-left text-sm text-sidebar-ink transition-colors hover:bg-sidebar-active/60 hover:text-white disabled:opacity-60 md:h-9">
          <span aria-hidden className="size-4 shrink-0" />
          <span className="flex-1">{DEMO_TOUR_NAME} · 10 min</span>
        </button>
      )}
    </div>
  );
}
