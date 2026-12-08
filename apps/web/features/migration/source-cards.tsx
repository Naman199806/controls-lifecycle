"use client";
/** Source cards (brief 105): what we take, how we take it, and what we never do. Grouped by kind of system. */
import { Badge, cx } from "@/components/ui/primitives";
import { entityLabel, groupSources, METHOD_LABEL } from "./center-logic";
import type { SourceCard } from "./center-types";

export function SourceCards({ sources, selected, onSelect }:
  { sources: SourceCard[]; selected?: string | null; onSelect?: (key: string) => void }) {
  return (
    <div className="space-y-5">
      {groupSources(sources).map((g) => (
        <section key={g.group} aria-labelledby={`grp-${g.group}`}>
          <h3 id={`grp-${g.group}`} className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-muted">{g.label}</h3>
          <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {g.cards.map((c) => {
              const on = selected === c.key;
              const body = (
                <>
                  <span className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-ink">{c.label}</span>
                    <span className="flex flex-wrap gap-1">
                      {c.methods.map((m) => <Badge key={m} tone={m === "file_export" ? "neutral" : "info"}>{METHOD_LABEL[m]}</Badge>)}
                    </span>
                  </span>
                  <span className="mt-1.5 block text-sm text-ink">{c.takes}</span>
                  <span className="mt-1 block text-xs text-ink-muted"><span className="font-medium text-ink">How: </span>{c.how}</span>
                  <span className="mt-1 block text-xs text-ink-muted"><span className="font-medium text-ink">Never: </span>{c.never}</span>
                  <span className="mt-2 block text-xs text-ink-faint">
                    {c.entities.map(entityLabel).join(" · ")}
                    {c.api_sync ? " · scheduled API re-sync available" : ""}
                  </span>
                </>
              );
              const cls = cx("flex h-full w-full flex-col rounded-lg border bg-surface px-4 py-3 text-left shadow-card",
                on ? "border-accent ring-2 ring-accent/40" : "border-line hover:border-line-strong");
              return (
                <li key={c.key}>
                  {onSelect
                    ? <button type="button" aria-pressed={on} onClick={() => onSelect(c.key)}
                        className={cx(cls, "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent")}>{body}</button>
                    : <div className={cls}>{body}</div>}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
