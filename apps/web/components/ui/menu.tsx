"use client";
/**
 * Menu button (brief 103 nav primitive, rebuilt on Base UI in brief 208): a button that opens a list of links or
 * actions. Used for the context bar's sibling switchers and page headers' "More ▾". Base UI gives the keyboard
 * (arrows, Home/End, typeahead, Escape, Tab), focus return to the button, outside-click close and collision-aware
 * positioning; scrolling inside the list keeps it open. Same props as before.
 */
import { Menu as BaseMenu } from "@base-ui/react/menu";
import Link from "next/link";
import type { ReactNode } from "react";
import { cx } from "./primitives";

export type MenuItem =
  | { label: string; href: string; current?: boolean; hint?: string }
  | { label: string; onSelect: () => void; hint?: string; disabled?: boolean }
  | { separator: true }
  /** A small heading that groups the items after it (brief 143: the line's and machine's More menus). */
  | { group: string };

const ITEM = "flex min-h-11 w-full cursor-default items-center gap-2 rounded-md px-3 py-1.5 text-left text-sm text-ink outline-none data-[highlighted]:bg-accent-soft data-[disabled]:cursor-not-allowed data-[disabled]:text-ink-faint md:min-h-9";

export function Menu({ label, buttonLabel, items, align = "start", className, buttonClassName, heading }: {
  /** Accessible name of the button (e.g. "Switch line"). */
  label: string;
  /** What the button shows; defaults to a chevron only. */
  buttonLabel?: ReactNode;
  items: MenuItem[];
  align?: "start" | "end";
  className?: string;
  buttonClassName?: string;
  heading?: string;
}) {
  return (
    <div className={cx("relative inline-flex", className)}>
      <BaseMenu.Root>
        <BaseMenu.Trigger aria-label={buttonLabel ? undefined : label} title={buttonLabel ? undefined : label}
          className={cx("group inline-flex items-center justify-center gap-1 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent", buttonClassName)}>
          {buttonLabel}
          <svg viewBox="0 0 16 16" aria-hidden className="size-3.5 shrink-0 transition-transform group-data-[popup-open]:rotate-180" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round">
            <path d="M4.5 6.5 8 10l3.5-3.5" />
          </svg>
        </BaseMenu.Trigger>
        <BaseMenu.Portal>
          <BaseMenu.Positioner side="bottom" align={align} sideOffset={4} collisionPadding={8} className="z-50 outline-none">
            <BaseMenu.Popup aria-label={label}
              className="max-h-[min(60vh,var(--available-height))] min-w-56 max-w-[calc(100vw-2rem)] overflow-y-auto rounded-lg border border-line bg-surface p-1 shadow-pop outline-none">
              {heading && <p className="px-3 pb-1 pt-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink-faint">{heading}</p>}
              {items.map((it, i) => {
                if ("separator" in it) return <BaseMenu.Separator key={i} className="my-1 border-t border-line" />;
                if ("group" in it) {
                  return <p key={i} role="presentation" className={cx("px-3 pb-1 text-[11px] font-semibold uppercase tracking-wide text-ink-faint", i > 0 ? "mt-1 border-t border-line pt-2" : "pt-1.5")}>{it.group}</p>;
                }
                if ("href" in it) {
                  return (
                    <BaseMenu.LinkItem key={i} render={<Link href={it.href} />} closeOnClick label={it.label}
                      aria-current={it.current ? "page" : undefined} className={cx(ITEM, it.current && "font-medium")}>
                      <span className="min-w-0 flex-1 truncate">{it.label}</span>
                      {it.current && <span aria-hidden className="text-accent-strong">✓</span>}
                      {it.hint && <span className="shrink-0 text-xs text-ink-muted">{it.hint}</span>}
                    </BaseMenu.LinkItem>
                  );
                }
                return (
                  <BaseMenu.Item key={i} label={it.label} disabled={it.disabled} onClick={() => it.onSelect()} className={ITEM}>
                    <span className="min-w-0 flex-1 truncate">{it.label}</span>
                    {it.hint && <span className="shrink-0 text-xs text-ink-muted">{it.hint}</span>}
                  </BaseMenu.Item>
                );
              })}
            </BaseMenu.Popup>
          </BaseMenu.Positioner>
        </BaseMenu.Portal>
      </BaseMenu.Root>
    </div>
  );
}
