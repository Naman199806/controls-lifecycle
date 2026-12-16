"use client";
/** The hub's tab row and the open tab. Each tab is the existing page's own component, handed in by app/me. */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import type { ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import { parseTab, tabHref, TABS, type TabKey } from "./logic";

export function MeHub({ tabs }: { tabs: Record<TabKey, ReactNode> }) {
  const active = parseTab(useSearchParams().get("tab"));
  return (
    <>
      <nav aria-label="Me" className="mb-5 flex gap-1 overflow-x-auto border-b border-line print:hidden">
        {TABS.map((t) => (
          <Link key={t.key} href={tabHref(t.key)} aria-current={t.key === active ? "page" : undefined}
            className={cx("-mb-px inline-flex min-h-11 shrink-0 items-center whitespace-nowrap border-b-2 px-3 text-sm font-medium",
              t.key === active ? "border-accent text-ink" : "border-transparent text-ink-muted hover:text-ink")}>
            {t.label}
          </Link>
        ))}
      </nav>
      <div key={active}>{tabs[active]}</div>
    </>
  );
}
