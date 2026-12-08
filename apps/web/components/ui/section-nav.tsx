"use client";
/**
 * Hub navigation (brief 103 nav primitive): a row of at most six primary section tabs, and under the active
 * section a row of pills for its pages. Line and machine hubs both use it, so they look and behave the same.
 * Links only (each section and page is a real URL), with aria-current on the active ones.
 */
import Link from "next/link";
import { cx } from "./primitives";

export interface NavSection { key: string; label: string; href: string; subs: { key: string; label: string; href: string }[] }

const TAB = "-mb-px inline-flex h-10 shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 px-3 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent md:h-9";
const PILL = "inline-flex h-10 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-8";

export function SectionNav({ label, sections, active, badges, className }: {
  label: string;
  sections: NavSection[];
  active: { section: string; sub: string | null } | null;
  /** Small counts by section or page key; shown only above zero. */
  badges?: Record<string, string | null | undefined>;
  className?: string;
}) {
  const current = sections.find((s) => s.key === active?.section);
  return (
    <div className={cx("mb-5", className)}>
      <nav aria-label={label} className="flex gap-1 overflow-x-auto overflow-y-hidden border-b border-line" data-primary-tabs>
        {sections.map((s) => {
          const on = s.key === active?.section;
          const badge = badges?.[s.key];
          return (
            <Link key={s.key} href={s.href} aria-current={on ? "page" : undefined}
              className={cx(TAB, on ? "border-accent text-ink" : "border-transparent text-ink-muted hover:border-line-strong hover:text-ink")}>
              {s.label}
              {badge && <><span aria-hidden className="rounded-full bg-surface-sunken px-1.5 text-xs tabular-nums text-ink-muted">{badge}</span><span className="sr-only"> ({badge} to look at)</span></>}
            </Link>
          );
        })}
      </nav>
      {current && current.subs.length > 0 && (
        <nav aria-label={`${current.label} pages`} className="mt-3 flex gap-2 overflow-x-auto overflow-y-hidden pb-0.5">
          {current.subs.map((p) => {
            const on = p.key === active?.sub;
            const badge = badges?.[p.key];
            return (
              <Link key={p.key} href={p.href} aria-current={on ? "page" : undefined}
                className={cx(PILL, on ? "border-accent bg-accent-soft font-medium text-ink" : "border-line bg-surface text-ink-muted hover:border-line-strong hover:text-ink")}>
                {p.label}
                {badge && <><span aria-hidden className="rounded-full bg-surface-sunken px-1.5 text-xs tabular-nums text-ink-muted">{badge}</span><span className="sr-only"> ({badge} to look at)</span></>}
              </Link>
            );
          })}
        </nav>
      )}
    </div>
  );
}
