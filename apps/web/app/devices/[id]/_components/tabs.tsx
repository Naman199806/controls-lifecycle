"use client";
import { useRef, type KeyboardEvent } from "react";
import { cx } from "@/components/ui/primitives";

export interface TabDef<K extends string> { key: K; label: string; badge?: string | number | null }

/** Underlined tab bar; scrolls sideways on narrow screens. Promote to components/ui. */
export function Tabs<K extends string>({ tabs, active, onChange, idPrefix }: {
  tabs: TabDef<K>[]; active: K; onChange: (k: K) => void; idPrefix: string;
}) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  function onKey(e: KeyboardEvent, i: number) {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    const next = tabs[(i + d + tabs.length) % tabs.length];
    onChange(next.key);
    refs.current[next.key]?.focus();
  }
  return (
    <div role="tablist" aria-label="Device sections" className="-mx-4 mb-4 flex overflow-x-auto border-b border-line px-4 sm:mx-0 sm:px-0">
      {tabs.map((t, i) => {
        const on = t.key === active;
        return (
          <button key={t.key} ref={(el) => { refs.current[t.key] = el; }} type="button" role="tab"
            id={`${idPrefix}-tab-${t.key}`} aria-controls={`${idPrefix}-panel-${t.key}`} aria-selected={on} tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.key)} onKeyDown={(e) => onKey(e, i)}
            className={cx("-mb-px flex h-11 shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 px-3 text-sm font-medium transition-colors",
              on ? "border-accent text-ink" : "border-transparent text-ink-muted hover:border-line-strong hover:text-ink")}>
            {t.label}
            {t.badge != null && t.badge !== "" && (
              <span className="rounded-full bg-surface-sunken px-1.5 text-xs tabular-nums text-ink-muted">{t.badge}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}
