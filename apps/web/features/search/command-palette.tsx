"use client";
/**
 * Search everywhere (Ctrl/⌘ K). A modal combobox: type, arrow through results, Enter to open, Escape to
 * close (focus returns to where it was). Results are grouped by kind; the listbox uses
 * aria-activedescendant so screen readers announce the highlighted result while focus stays in the input.
 */
import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { cx } from "@/components/ui/primitives";
import { usePersona } from "@/features/personas/persona-provider";
import { useRole } from "@/features/roles";
import { useCanOpen } from "@/features/sidebar-prefs/access";
import { helpSearchItems } from "../help/pages";
import { detectAnswer, faultAnswer, partAnswer } from "./answers";
import { loadFaultFixes, loadPartCard, loadSearchIndex } from "./load";
import { KIND_LABEL, pageEntries, rankSearch, type SearchItem } from "./rank";
import { resolveActions } from "./actions/resolve";
import { useActionAccess, useTicketInContext } from "./actions/use-actions";
import { SHORTCUTS } from "./shortcut-keys";
import {
  pushRecent, pushRecentSearch, readPinnedSearches, readPins, readRecent, readRecentSearches, togglePin, togglePinnedSearch, type PinnedLine,
} from "./recent";

export interface PaletteContext { lineId?: string | null; machineId?: string | null; machineLineId?: string | null }

const looksLikePart = (q: string) => /\d/.test(q) && q.replace(/\s/g, "").length >= 3;

const HELP_ITEMS = helpSearchItems();

export function CommandPalette({ open, onClose, context, seed = "" }: { open: boolean; onClose: () => void; context: PaletteContext; seed?: string }) {
  if (!open) return null;
  return <PaletteDialog onClose={onClose} context={context} seed={seed} />;
}

interface Group { key: string; label: string; items: { item: SearchItem; n: number }[] }
const lineIdOf = (item: SearchItem) => (item.kind === "line" ? /^\/lines\/([^/?#]+)/.exec(item.href)?.[1] ?? null : null);

function PaletteDialog({ onClose, context, seed }: { onClose: () => void; context: PaletteContext; seed: string }) {
  const router = useRouter();
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const [q, setQ] = useState(seed);
  const [recent] = useState<SearchItem[]>(() => readRecent());
  const [pins, setPins] = useState<PinnedLine[]>(() => readPins());
  const [recentQ] = useState<string[]>(() => readRecentSearches());
  const [pinnedQ, setPinnedQ] = useState<string[]>(() => readPinnedSearches());
  const [answer, setAnswer] = useState<{ key: string; title: string; rows: SearchItem[] } | null>(null);
  const [active, setActive] = useState(0);
  const [index, setIndex] = useState<{ items: SearchItem[]; loading: boolean; failed: boolean }>({ items: [], loading: true, failed: false });

  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    input.current?.focus();
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    let live = true;
    loadSearchIndex().then(
      (items) => { if (live) setIndex({ items, loading: false, failed: false }); },
      () => { if (live) setIndex({ items: [], loading: false, failed: true }); },
    );
    return () => { live = false; document.body.style.overflow = overflow; before?.focus?.(); };
  }, []);

  const { role } = useRole();
  const { admin } = usePersona();
  const can = useCanOpen();
  const pages = useMemo(() => pageEntries(context, { role, admin }, can), [context, role, admin, can]);
  const access = useActionAccess();
  const ticketId = useTicketInContext();
  const idOf = (href: string, root: string) => decodeURIComponent(new RegExp("^/" + root + "/([^/?#]+)").exec(href)?.[1] ?? "");
  const known = useMemo(() => ({
    lines: index.items.filter((i) => i.kind === "line").map((i) => ({ id: idOf(i.href, "lines"), name: i.label })).filter((p) => p.id),
    machines: index.items.filter((i) => i.kind === "machine").map((i) => ({ id: idOf(i.href, "machines"), name: i.label, lineId: null as string | null })).filter((p) => p.id),
  }), [index.items]);
  const showHelp = q.trim() === "?";
  const actionHits = useMemo(
    () => (showHelp ? [] : resolveActions(q, { lineId: context.lineId ?? context.machineLineId, machineId: context.machineId, ticketId }, known, access)),
    [q, showHelp, context, ticketId, known, access]);
  // Brief 263: one exact fault code or part number gets an answer card (fixes, line book page / stock, where used, alternates).
  const ask = useMemo(() => (!showHelp && q.trim() && !index.loading ? detectAnswer(q, index.items) : null), [q, showHelp, index.loading, index.items]);
  const askKey = ask ? JSON.stringify(ask) : "";
  useEffect(() => {
    if (!ask) return;
    let live = true;
    const timer = setTimeout(() => {
      const card = ask.kind === "fault" ? loadFaultFixes(ask.code, ask.machineIds).then((fixes) => faultAnswer(ask, fixes)) : loadPartCard(ask.catalog).then(partAnswer);
      card.then((a) => { if (live) setAnswer({ key: askKey, ...a }); }, () => { /* no card: the results below still work */ });
    }, 120);
    return () => { live = false; clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- askKey is the serialized ask
  }, [askKey]);
  const shownAnswer = ask && answer?.key === askKey ? answer : null;
  const results = useMemo(() => {
    const query = q.trim();
    if (!query || showHelp) return [];
    const ranked = rankSearch([...pages, ...HELP_ITEMS, ...index.items], query, { perKind: 6, limit: 30 });
    if (looksLikePart(query)) {
      ranked.push({ kind: "catalog", label: `Look up “${query}” in Spares`, href: `/spares?catalog=${encodeURIComponent(query)}`, sublabel: "Catalog" });
    }
    return ranked;
  }, [q, showHelp, pages, index.items]);

  const grouped = useMemo(() => {
    const out: Group[] = [];
    const add = (key: string, label: string, list: SearchItem[]) => { if (list.length) out.push({ key, label, items: list.map((item) => ({ item, n: 0 })) }); };
    const toItem = (h: (typeof actionHits)[number]): SearchItem => ({ kind: "action", label: h.label, sublabel: h.sublabel, href: h.href, shortcut: h.shortcut });
    add("here", "Here", actionHits.filter((h) => h.here).map(toItem));
    add("actions", "Actions", actionHits.filter((h) => !h.here).map(toItem));
    if (shownAnswer && q.trim()) add("answer", shownAnswer.title, shownAnswer.rows);
    if (q.trim()) {
      for (const kind of uniqueKinds(results).filter((k) => k !== "action")) add(kind, KIND_LABEL[kind], results.filter((r) => r.kind === kind));
    } else {
      // Before typing: your pinned lines, the last 8 things you opened, then the main places.
      const saved = (list: string[], note: string) => list.map((s): SearchItem => ({ kind: "answer", label: s, sublabel: note, href: "", search: s }));
      add("pinned-q", "Pinned searches", saved(pinnedQ, "Pinned search"));
      add("pinned", "Pinned lines", pins.map((p): SearchItem => ({ kind: "line", label: p.name, href: `/lines/${encodeURIComponent(p.id)}`, sublabel: "Pinned" })));
      add("recent-q", "Recent searches", saved(recentQ.filter((s) => !pinnedQ.some((p) => p.toLowerCase() === s.toLowerCase())), "Search again"));
      add("recent", "Recent", recent);
      add("go", "Go to", pages.filter((p) => p.sublabel === "Menu" || p.sublabel?.startsWith("Line ›")).slice(0, 12));
    }
    let n = 0;
    for (const g of out) for (const it of g.items) it.n = n++;
    return out;
  }, [results, q, pins, recent, pages, actionHits, shownAnswer, pinnedQ, recentQ]);
  const flat = useMemo(() => grouped.flatMap((g) => g.items.map((i) => i.item)), [grouped]);
  const current = Math.min(active, Math.max(flat.length - 1, 0));

  useEffect(() => {
    list.current?.querySelector(`[data-n="${current}"]`)?.scrollIntoView({ block: "nearest" });
  }, [current]);

  function go(item: SearchItem | undefined) {
    if (!item) return;
    if (item.search) { setQ(item.search); setActive(0); input.current?.focus(); return; }
    if (item.kind !== "action") { pushRecent(item); pushRecentSearch(q); }
    onClose();
    router.push(item.href);
  }

  function pin(item: SearchItem | undefined) {
    const id = item && lineIdOf(item);
    if (item && id) setPins(togglePin({ id: decodeURIComponent(id), name: item.label }));
  }

  const queryPinned = pinnedQ.some((p) => p.toLowerCase() === q.trim().replace(/\s+/g, " ").toLowerCase());
  const pinQuery = (query: string) => setPinnedQ(togglePinnedSearch(query));

  function onKey(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => (flat.length ? (Math.min(a, flat.length - 1) + 1) % flat.length : 0)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => (flat.length ? (Math.min(a, flat.length - 1) - 1 + flat.length) % flat.length : 0)); }
    else if (e.key === "Home" && e.ctrlKey) { e.preventDefault(); setActive(0); }
    else if (e.key === "End" && e.ctrlKey) { e.preventDefault(); setActive(Math.max(flat.length - 1, 0)); }
    else if (e.key === "Enter") { e.preventDefault(); go(flat[current]); }
    else if (e.altKey && e.key.toLowerCase() === "p") { e.preventDefault(); pin(flat[current]); }
    else if (e.altKey && e.key.toLowerCase() === "s") { e.preventDefault(); pinQuery(q); }
    else if (e.key === "Escape") { e.preventDefault(); onClose(); }
    else if (e.key === "Tab") { e.preventDefault(); } // focus stays in the dialog: one field, arrows move
  }

  const listId = `${id}-list`;
  const optId = (n: number) => `${id}-opt-${n}`;
  return (
    <div data-shell-chrome className="fixed inset-0 z-[60]">
      <div aria-hidden className="absolute inset-0 bg-ink/50" onClick={onClose} />
      <div role="dialog" aria-modal="true" aria-label="Search everywhere"
        className="relative mx-auto mt-0 flex h-full max-h-full w-full flex-col overflow-hidden bg-surface shadow-pop md:mt-[12vh] md:h-auto md:max-h-[70vh] md:max-w-xl md:rounded-lg">
        <div className="flex items-center gap-2 border-b border-line px-3">
          <svg viewBox="0 0 16 16" aria-hidden className="size-4 shrink-0 text-ink-muted" fill="none" stroke="currentColor" strokeWidth={1.4} strokeLinecap="round">
            <path d="M7 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM14 14l-3.5-3.5" />
          </svg>
          <input ref={input} value={q} onChange={(e) => { setQ(e.target.value); setActive(0); }} onKeyDown={onKey}
            role="combobox" aria-expanded="true" aria-controls={listId} aria-autocomplete="list"
            aria-activedescendant={flat.length ? optId(current) : undefined} aria-label="Search machines, lines, parts, fault codes and pages"
            placeholder="Machines, lines, catalog numbers, fault codes, pages…"
            className="h-12 min-w-0 flex-1 bg-transparent text-base text-ink placeholder:text-ink-faint focus:outline-none md:text-sm" />
          {q.trim().length >= 2 && !showHelp && (
            <button type="button" aria-pressed={queryPinned} aria-label={queryPinned ? "Unpin this search" : "Pin this search"} onClick={() => { pinQuery(q); input.current?.focus(); }}
              className={cx("grid size-8 shrink-0 place-items-center rounded-md text-sm hover:bg-surface-sunken focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent", queryPinned ? "text-accent" : "text-ink-faint")}>
              {queryPinned ? "★" : "☆"}
            </button>
          )}
          <button type="button" onClick={onClose}
            className="h-8 shrink-0 rounded-md border border-line px-2 text-xs text-ink-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
            Esc<span className="sr-only"> to close search</span>
          </button>
        </div>
        <ul ref={list} id={listId} role="listbox" aria-label="Search results" className="min-h-0 flex-1 overflow-y-auto py-1">
          {showHelp && (
            <li role="presentation" data-palette-help>
              <p className="px-3 pb-1 pt-2 text-xs font-semibold text-ink-faint">Shortcuts</p>
              <dl className="px-3 pb-2">
                {SHORTCUTS.map((sc) => (
                  <div key={sc.keys} className="flex items-start gap-3 py-1.5">
                    <dt className="w-24 shrink-0"><kbd className="rounded border border-line bg-surface-sunken px-1.5 py-0.5 font-sans text-xs text-ink">{sc.keys}</kbd></dt>
                    <dd className="text-sm text-ink-muted">{sc.does}</dd>
                  </div>
                ))}
              </dl>
            </li>
          )}
          {grouped.map((g) => (
            <li key={g.key} role="presentation">
              <p aria-hidden className="px-3 pb-1 pt-2 text-xs font-semibold text-ink-faint">
                {g.label}
              </p>
              <ul role="group" aria-label={g.label}>
                {g.items.map(({ item, n }) => (
                  <li key={`${g.key}-${item.kind}-${item.href}-${item.label}`} id={optId(n)} data-n={n} role="option" aria-selected={n === current}
                    onMouseEnter={() => setActive(n)} onMouseDown={(e) => e.preventDefault()} onClick={() => go(item)}
                    className={cx("mx-1 flex min-h-10 cursor-pointer items-center gap-3 rounded-md px-2 py-1.5",
                      n === current ? "bg-accent-soft text-ink" : "text-ink")}>
                    <span className={cx("min-w-0 flex-1 truncate", (item.kind === "catalog" || item.kind === "fault") && !item.label.includes(" ") ? "font-mono text-sm" : "text-sm")}>
                      {item.label}
                    </span>
                    {item.shortcut && <kbd className="shrink-0 rounded border border-line bg-surface-sunken px-1.5 py-0.5 font-sans text-xs text-ink-muted">{item.shortcut}</kbd>}
                    {item.sublabel && <span className="max-w-[50%] shrink-0 truncate text-xs text-ink-muted">{item.sublabel}</span>}
                    {item.search && pinnedQ.some((p) => p.toLowerCase() === item.search!.toLowerCase()) && (
                      <button type="button" tabIndex={-1} aria-pressed aria-label={`Unpin search ${item.search}`}
                        onClick={(e) => { e.stopPropagation(); pinQuery(item.search!); }}
                        className="grid size-8 shrink-0 place-items-center rounded-md text-xs text-accent hover:bg-surface-sunken">★</button>
                    )}
                    {lineIdOf(item) && (() => {
                      const pinned = pins.some((p) => encodeURIComponent(p.id) === lineIdOf(item));
                      return (
                        <button type="button" tabIndex={-1} aria-pressed={pinned} aria-label={`${pinned ? "Unpin" : "Pin"} ${item.label}`}
                          onClick={(e) => { e.stopPropagation(); pin(item); }}
                          className={cx("grid size-8 shrink-0 place-items-center rounded-md text-xs hover:bg-surface-sunken", pinned ? "text-accent" : "text-ink-faint")}>
                          {pinned ? "★" : "☆"}
                        </button>
                      );
                    })()}
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
        <div className="border-t border-line px-3 py-2 text-xs text-ink-muted" aria-live="polite">
          {index.loading ? "Loading machines, parts and fault codes…"
            : index.failed ? "Could not load machines and parts. Pages are still searchable."
            : showHelp ? "Shortcuts. Clear the ? to search again."
            : q.trim() && flat.length === 0 ? `Nothing matches “${q.trim()}”.`
            : q.trim() ? `${flat.length} result${flat.length === 1 ? "" : "s"}. Arrow keys to move, Enter to open.`
            : "Type to search, or an action like “ticket L3 conveyor jam”. ? lists shortcuts. Alt P pins a line, Alt S pins a search."}
        </div>
      </div>
    </div>
  );
}

function uniqueKinds(items: SearchItem[]): SearchItem["kind"][] {
  const out: SearchItem["kind"][] = [];
  for (const i of items) if (!out.includes(i.kind)) out.push(i.kind);
  return out;
}
