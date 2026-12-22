"use client";
/**
 * "Go to…" (brief 162): a box at the top of the sidebar that filters modules by name as you type. Enter opens the
 * first match, Escape clears it, and "/" focuses it from anywhere that is not a text field. Matching is pure
 * (`matchModules` in ./nav-items, tested in nav-search.test.ts). Ctrl/⌘ K search still finds lines, machines and
 * fault codes; this box only jumps between modules.
 */
import { useRouter } from "next/navigation";
import { navLabel } from "@/lib/i18n/nav-label";
import { useShellT } from "@/lib/i18n/shell";
import { useEffect, useRef } from "react";
import { Icon } from "./icons";
import { isTypingTarget, matchModules, moduleHref, type Me, type NavItem } from "./nav-items";
import { useShell } from "./shell-state";

/** The menu as the person reads it: matched in their language, and still by the English name. */
const inWords = (t: (k: string) => string, items: NavItem[]) =>
  items.map((i) => (navLabel(t, i.label) === i.label ? i : { ...i, label: navLabel(t, i.label), aliases: [...(i.aliases ?? []), i.label] }));

export function NavSearch({ query, onQuery, items, lineId, me, onNavigate, shortcut = false, listId }: {
  query: string; onQuery: (q: string) => void; items: NavItem[]; lineId: string | null; me?: Me;
  onNavigate?: () => void; shortcut?: boolean; listId: string;
}) {
  const router = useRouter();
  const { openSearch } = useShell();
  const box = useRef<HTMLInputElement>(null);
  const { t } = useShellT();

  useEffect(() => {
    if (!shortcut) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
      if (isTypingTarget(document.activeElement as HTMLElement | null)) return;
      if (!box.current || box.current.offsetParent === null) return;   // hidden (phone, collapsed)
      e.preventDefault();
      box.current.focus();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [shortcut]);

  const hits = matchModules(query, inWords(t, items));
  return (
    <div className="relative px-3 pb-2">
      <label className="sr-only" htmlFor={`${listId}-box`}>{t("shell.goto")}</label>
      <Icon name="search" className="pointer-events-none absolute left-5 top-2.5 size-3.5 text-sidebar-ink/60" />
      <input ref={box} id={`${listId}-box`} type="search" value={query} placeholder={t("shell.goto")} autoComplete="off"
        aria-controls={query ? listId : undefined} aria-describedby={`${listId}-hint`}
        onChange={(e) => onQuery(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && hits[0]) {
            e.preventDefault();
            router.push(moduleHref(hits[0], lineId, me));
            onQuery("");
            box.current?.blur();
            onNavigate?.();
          } else if (e.key === "Enter" && query.trim()) {
            e.preventDefault();
            openSearch(query.trim());          // no module by that name: search machines, parts, faults and the rest
            onQuery("");
            box.current?.blur();
            onNavigate?.();
          } else if (e.key === "Escape" && query) {
            e.preventDefault();
            e.stopPropagation();
            onQuery("");
          }
        }}
        className="h-8 w-full rounded-md border border-white/10 bg-sidebar-active/40 pl-7 pr-7 text-sm text-white placeholder:text-sidebar-ink/60 focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent [&::-webkit-search-cancel-button]:hidden" />
      {shortcut && !query && (
        <kbd aria-hidden className="pointer-events-none absolute right-5 top-1.5 rounded border border-white/15 px-1 font-mono text-xs leading-4 text-sidebar-ink/60">/</kbd>
      )}
      <span id={`${listId}-hint`} className="sr-only">{t("shell.goto_hint")}</span>
      <span aria-live="polite" className="sr-only">{query ? t("shell.matches", { n: hits.length }) : ""}</span>
    </div>
  );
}

/** The matches, shown instead of the sections while the box has text. */
export function NavSearchResults({ id, query, items, render, onSearchAll }: {
  id: string; query: string; items: NavItem[]; render: (item: NavItem) => React.ReactNode; onSearchAll?: (q: string) => void;
}) {
  const { t } = useShellT();
  const hits = matchModules(query, inWords(t, items));
  return (
    <ul id={id} aria-label={t("shell.matching")} className="space-y-0.5">
      {hits.length ? hits.map(render) : <li className="px-3 py-2 text-sm text-sidebar-ink/70">{t("shell.no_module", { query: query.trim() })}</li>}
      {onSearchAll && (
        <li>
          <button type="button" onClick={() => onSearchAll(query.trim())}
            className="flex h-10 w-full items-center gap-2 rounded-md px-3 text-left text-sm text-sidebar-ink hover:bg-sidebar-active/60 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
            <Icon name="search" className="size-4 shrink-0" />
            <span className="min-w-0 truncate">{t("shell.search_everything", { query: query.trim() })}</span>
          </button>
        </li>
      )}
    </ul>
  );
}
