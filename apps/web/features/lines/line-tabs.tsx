"use client";
/** LineTabs: the line hub's tab bar, shared by every line sub-page (brief 90). */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cx } from "@/components/ui/primitives";
import { activeLineTab, lineTabs, type LineTabKey } from "./tabs";

const TAB = "-mb-px inline-flex h-10 shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 px-3 text-sm font-medium transition-colors md:h-9";

export function LineTabs({ lineId, counts }: { lineId: string; counts?: Partial<Record<LineTabKey, number | null>> }) {
  const active = activeLineTab(usePathname() ?? "", lineId);
  return (
    <nav aria-label="Line sections" className="mb-5 flex gap-1 overflow-x-auto border-b border-line">
      {lineTabs(lineId).map((t) => {
        const on = t.key === active;
        const n = counts?.[t.key];
        return (
          <Link key={t.key} href={t.href} aria-current={on ? "page" : undefined}
            className={cx(TAB, on ? "border-accent text-ink" : "border-transparent text-ink-muted hover:border-line-strong hover:text-ink")}>
            {t.label}
            {n != null && n > 0 && <span className="rounded-full bg-surface-sunken px-1.5 text-xs tabular-nums text-ink-muted">{n > 99 ? "99+" : n}</span>}
          </Link>
        );
      })}
    </nav>
  );
}
