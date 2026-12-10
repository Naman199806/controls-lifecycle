"use client";
/**
 * Hub navigation (brief 103 nav primitive): a row of at most six primary section tabs, and under the active
 * section a row of pills for its pages. Line and machine hubs both use it, so they look and behave the same.
 * Links only (each section and page is a real URL), with aria-current on the active ones.
 * Brief 143: an optional grouped "More" menu at the end of the tab row holds every other page of the hub, one
 * click away. On a page from that menu, the More tab is the active one and names the page.
 */
import Link from "next/link";
import { Menu, type MenuItem } from "./menu";
import { cx } from "./primitives";

export interface NavSection { key: string; label: string; href: string; subs: { key: string; label: string; href: string }[] }
export interface NavMoreGroup { label: string; items: { key: string; label: string; href: string }[] }

const TAB = "-mb-px inline-flex h-10 shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 px-1.5 sm:px-3 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent md:h-9";
const PILL = "inline-flex h-10 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-8";

/** Menu items for a grouped More menu, the current page checked. */
export function moreMenuItems(groups: NavMoreGroup[], currentKey: string | null, badges?: Record<string, string | null | undefined>): MenuItem[] {
  return groups.flatMap((g) => [{ group: g.label } as MenuItem, ...g.items.map((p) => {
    const badge = badges?.[p.key];
    return { label: p.label, href: p.href, current: p.key === currentKey, ...(badge ? { hint: `${badge} to review` } : {}) };
  })]);
}

export function SectionNav({ label, sections, active, badges, className, more }: {
  label: string;
  sections: NavSection[];
  active: { section: string; sub: string | null } | null;
  /** Small counts by section or page key; shown only above zero. */
  badges?: Record<string, string | null | undefined>;
  className?: string;
  /** Every other page of the hub, grouped. Active when `active.section` is "more". */
  more?: NavMoreGroup[];
}) {
  const current = sections.find((s) => s.key === active?.section);
  const onMore = active?.section === "more";
  const moreLabel = onMore ? more?.flatMap((g) => g.items).find((p) => p.key === active?.sub)?.label : undefined;
  return (
    <div className={cx("mb-5", className)}>
      <div className="flex items-end border-b border-line">
        <nav aria-label={label} className="flex min-w-0 flex-1 gap-0 overflow-x-auto overflow-y-hidden sm:gap-1" data-primary-tabs>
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
        {more && more.length > 0 && (
          <Menu label={`More ${label.toLowerCase()}`} align="end" items={moreMenuItems(more, onMore ? active?.sub ?? null : null, badges)}
            buttonLabel={<span className="max-w-[7.5rem] truncate sm:max-w-[12rem]">{moreLabel ? <>More<span className="text-ink-muted"> · {moreLabel}</span></> : "More"}</span>}
            className="shrink-0"
            buttonClassName={cx(TAB, "rounded-none", onMore ? "border-accent text-ink" : "border-transparent text-ink-muted hover:border-line-strong hover:text-ink")} />
        )}
      </div>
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
