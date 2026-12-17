"use client";
/**
 * Tabs (brief 248) on Base UI: arrow keys move between tabs, Home/End jump, the panel is labelled by its tab.
 * Use for views of the same thing on one page (Overview, Parts, History). For moving between pages use SectionNav.
 */
import { Tabs as BaseTabs } from "@base-ui/react/tabs";
import type { ReactNode } from "react";
import { cx } from "./primitives";

export interface TabItem { value: string; label: ReactNode; count?: number | null; panel: ReactNode }

export function Tabs({ items, defaultValue, value, onValueChange, label, className }: {
  items: TabItem[]; defaultValue?: string; value?: string; onValueChange?: (v: string) => void;
  /** Accessible name of the tab list. */
  label: string; className?: string;
}) {
  return (
    <BaseTabs.Root value={value} defaultValue={value === undefined ? (defaultValue ?? items[0]?.value) : undefined}
      onValueChange={onValueChange ? (v) => onValueChange(String(v)) : undefined} className={className}>
      <BaseTabs.List aria-label={label} className="flex gap-1 overflow-x-auto border-b border-line">
        {items.map((t) => (
          <BaseTabs.Tab key={t.value} value={t.value}
            className="-mb-px inline-flex min-h-11 shrink-0 items-center gap-1.5 border-b-2 border-transparent px-3 text-sm text-ink-muted outline-none hover:text-ink focus-visible:ring-2 focus-visible:ring-focus data-[active]:border-focus data-[active]:font-medium data-[active]:text-ink md:min-h-9">
            {t.label}
            {t.count != null && <span className="text-xs tabular-nums text-ink-muted">{t.count}</span>}
          </BaseTabs.Tab>
        ))}
      </BaseTabs.List>
      {items.map((t) => (
        <BaseTabs.Panel key={t.value} value={t.value} className={cx("pt-4 outline-none focus-visible:ring-2 focus-visible:ring-focus")}>{t.panel}</BaseTabs.Panel>
      ))}
    </BaseTabs.Root>
  );
}
