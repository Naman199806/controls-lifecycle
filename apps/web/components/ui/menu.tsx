"use client";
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
  | { separator: true };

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
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => { if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); } }}
        className={cx("inline-flex items-center justify-center gap-1 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent", buttonClassName)}>
        {buttonLabel}
        <svg viewBox="0 0 16 16" aria-hidden className={cx("size-3.5 shrink-0 transition-transform", open && "rotate-180")} fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round">
          <path d="M4.5 6.5 8 10l3.5-3.5" />
        </svg>
      </button>
      {open && (
        <div ref={menu} id={`${id}-menu`} role="menu" aria-label={label} onKeyDown={onMenuKey}
          className={cx("absolute top-full z-50 mt-1 max-h-[60vh] min-w-56 max-w-[calc(100vw-2rem)] overflow-y-auto rounded-lg border border-line bg-surface p-1 shadow-pop",
            align === "end" ? "right-0" : "left-0")}>
          {heading && <p className="px-3 pb-1 pt-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink-faint">{heading}</p>}
          {items.map((it, i) => {
            if ("separator" in it) return <div key={i} role="separator" className="my-1 border-t border-line" />;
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
