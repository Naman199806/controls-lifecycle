"use client";
import type React from "react";
/**
 * Menu button (brief 103 nav primitive): a button that opens a list of links or actions. Used for the
 * context bar's sibling switchers and page headers' "More ▾". Keyboard: Enter/Space/ArrowDown open and focus
 * the first item, arrows move, Home/End jump, Escape closes and returns focus to the button, Tab closes.
 */
import Link from "next/link";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { cx } from "./primitives";

export type MenuItem =
  | { label: string; href: string; current?: boolean; hint?: string }
  | { label: string; onSelect: () => void; hint?: string; disabled?: boolean }
  | { separator: true }
  /** A small heading that groups the items after it (brief 143: the line's and machine's More menus). */
  | { group: string };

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
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<React.CSSProperties>({});
  const btn = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const id = useId();

  const focusables = () => Array.from(menu.current?.querySelectorAll<HTMLElement>('[role="menuitem"]:not([aria-disabled="true"])') ?? []);

  useEffect(() => {
    if (!open) return;
    const first = focusables().find((el) => el.getAttribute("aria-current") === "page") ?? focusables()[0];
    first?.focus();
    const onDown = (e: MouseEvent) => {
      if (!menu.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  // the menu is fixed-positioned: close it when the page scrolls or resizes instead of leaving it floating
  useEffect(() => {
    if (!open) return;
    const off = () => setOpen(false);
    // scrolling inside the menu's own list (a long More menu) must not close it
    const onScroll = (e: Event) => { if (!menu.current?.contains(e.target as Node)) setOpen(false); };
    window.addEventListener("resize", off);
    window.addEventListener("scroll", onScroll, true);
    return () => { window.removeEventListener("resize", off); window.removeEventListener("scroll", onScroll, true); };
  }, [open]);

  function close(refocus = true) {
    setOpen(false);
    if (refocus) btn.current?.focus();
  }

  function onMenuKey(e: React.KeyboardEvent) {
    const els = focusables();
    const i = els.indexOf(document.activeElement as HTMLElement);
    if (e.key === "ArrowDown") { e.preventDefault(); els[(i + 1) % els.length]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); els[(i - 1 + els.length) % els.length]?.focus(); }
    else if (e.key === "Home") { e.preventDefault(); els[0]?.focus(); }
    else if (e.key === "End") { e.preventDefault(); els.at(-1)?.focus(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === "Tab") { close(false); }
  }

  const ITEM = "flex min-h-10 w-full items-center gap-2 rounded-md px-3 py-1.5 text-left text-sm text-ink hover:bg-surface-sunken focus:bg-accent-soft focus:outline-none md:min-h-9";
  return (
    <div className={cx("relative inline-flex", className)}>
      <button ref={btn} type="button" aria-haspopup="menu" aria-expanded={open} aria-controls={open ? `${id}-menu` : undefined}
        aria-label={buttonLabel ? undefined : label} title={buttonLabel ? undefined : label}
        onClick={() => { setPos(menuPosition(btn.current, align)); setOpen((o) => !o); }}
        onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); setPos(menuPosition(btn.current, align)); setOpen(true); } }}
        className={cx("inline-flex items-center justify-center gap-1 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent", buttonClassName)}>
        {buttonLabel}
        <svg viewBox="0 0 16 16" aria-hidden className={cx("size-3.5 shrink-0 transition-transform", open && "rotate-180")} fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round">
          <path d="M4.5 6.5 8 10l3.5-3.5" />
        </svg>
      </button>
      {open && (
        <div ref={menu} id={`${id}-menu`} role="menu" aria-label={label} onKeyDown={onMenuKey}
          style={pos}
          className="fixed z-50 max-h-[60vh] min-w-56 max-w-[calc(100vw-2rem)] overflow-y-auto rounded-lg border border-line bg-surface p-1 shadow-pop">
          {heading && <p className="px-3 pb-1 pt-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink-faint">{heading}</p>}
          {items.map((it, i) => {
            if ("separator" in it) return <div key={i} role="separator" className="my-1 border-t border-line" />;
            if ("group" in it) {
              return <p key={i} role="presentation" className={cx("px-3 pb-1 text-[11px] font-semibold uppercase tracking-wide text-ink-faint", i > 0 ? "mt-1 border-t border-line pt-2" : "pt-1.5")}>{it.group}</p>;
            }
            if ("href" in it) {
              return (
                <Link key={i} href={it.href} role="menuitem" tabIndex={-1} aria-current={it.current ? "page" : undefined}
                  onClick={() => close(false)} className={cx(ITEM, it.current && "font-medium")}>
                  <span className="min-w-0 flex-1 truncate">{it.label}</span>
                  {it.current && <span aria-hidden className="text-accent-strong">✓</span>}
                  {it.hint && <span className="shrink-0 text-xs text-ink-muted">{it.hint}</span>}
                </Link>
              );
            }
            return (
              <button key={i} type="button" role="menuitem" tabIndex={-1} aria-disabled={it.disabled || undefined}
                onClick={() => { if (it.disabled) return; close(); it.onSelect(); }}
                className={cx(ITEM, it.disabled && "cursor-not-allowed text-ink-faint")}>
                <span className="min-w-0 flex-1 truncate">{it.label}</span>
                {it.hint && <span className="shrink-0 text-xs text-ink-muted">{it.hint}</span>}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

/** Fixed position under the button, so a scrolling or clipping parent (the context bar) cannot cut the menu off. */
function menuPosition(button: HTMLElement | null, align: "start" | "end" | undefined): React.CSSProperties {
  if (!button || typeof window === "undefined") return {};
  const r = button.getBoundingClientRect();
  const top = r.bottom + 4;
  return align === "end" ? { top, right: Math.max(8, window.innerWidth - r.right) } : { top, left: Math.max(8, r.left) };
}
