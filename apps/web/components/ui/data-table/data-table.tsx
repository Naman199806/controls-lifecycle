"use client";
/**
 * The one table (brief 181, extended by 250): every list sorts, filters, exports and remembers itself the same way.
 * Sort by any column, a search box plus per-column filters shown as removable chips, sticky header and first column,
 * column chooser with reorder, compact/comfortable rows, CSV of exactly what is shown, row selection with a bulk bar,
 * keyboard (arrows or j/k move, x selects, Enter opens), a row actions menu, and rows drawn by window from 200 rows up
 * so 5,000 rows scroll smoothly. Below 640 px (`sm`) the rows become cards: three fields and an expand control.
 * Sort, filters, hidden and ordered columns and density are remembered per table per user in this browser.
 * Loading, error and empty states are built in. Read-only: it never writes anywhere but localStorage.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { ErrorNotice } from "../error-notice";
import { Menu, type MenuItem } from "../menu";
import { Button, EmptyState, Input, Select, cx } from "../primitives";
import { useIsPhone } from "./use-phone";
import {
  addView, allSelected, announce, cardSplit, countLabel, defaultPrefs, displayText, distinctValues, filterChips, filterRows, headerLabel,
  moveColumn, navKey, orderColumns, parsePrefs, prefsKey, pruneSelection, removeChip, removeView, sameView, parseViews, viewsKey, rowHeight, scrollToRow, sortRows, stepIndex,
  toCsv, toggleId, virtualWindow, VIRTUAL_FROM, type Column, type Density, type Prefs, type SavedView, type Sort,
} from "./logic";

export interface DataTableProps<T> {
  /** Stable name of this table; the preferences are stored under it. */
  tableId: string;
  /** Accessible name of the table. */
  label: string;
  noun: { one: string; many: string };
  columns: Column<T>[];
  /** null = still loading. */
  rows: T[] | null;
  error?: unknown;
  rowId: (row: T) => string;
  /** Row click, Enter and the first column's link go here. */
  rowHref?: (row: T) => string;
  /** Hover or focus on a row: start loading what opening it will read (brief 260). The route itself is prefetched for rowHref. */
  onRowIntent?: (row: T) => void;
  /** Row click and Enter call this instead (a master/detail list). */
  onRowOpen?: (row: T) => void;
  /** The row that is selected (master/detail). */
  activeId?: string | null;
  defaultSort?: Sort | null;
  /** Shown when there are no rows at all. */
  empty?: ReactNode;
  emptyText?: { title: string; body?: string };
  /** File name of the CSV, without extension. */
  csvName?: string;
  /** Extra controls in the toolbar (for example a "Log a stop" button). */
  toolbar?: ReactNode;
  /** Above the toolbar: saved views, tabs. */
  above?: ReactNode;
  /** A second line under a row (spares: why). Rows with an expanded line are not windowed. */
  renderExpanded?: (row: T) => ReactNode;
  expandedIds?: Set<string>;
  /** Under a phone card. */
  cardFooter?: (row: T) => ReactNode;
  testId?: string;
  /** Test id of each row (default "dt-row"). */
  rowTestId?: string;
  /** j and k move between rows (default on). Off when the page has its own j/k. */
  jkKeys?: boolean;
  /** Search text to start with (a deep link); wins over the remembered search. */
  initialQuery?: string;
  maxHeightClass?: string;
  /** Checkbox column, `x` to select, and the bulk bar. */
  selectable?: boolean;
  /** Bulk bar content for the selected row ids; it is shown while something is selected. `rows` are the selected rows
   *  themselves (brief 261), so a bulk action can name them in its preview without looking them up. */
  bulkBar?: (ids: string[], clear: () => void, rows: T[]) => ReactNode;
  /** Called whenever the selection changes (so a page can keep its own bulk bar). */
  onSelectionChange?: (ids: string[]) => void;
  /** A "⋯" menu at the end of each row. */
  rowActions?: (row: T) => MenuItem[];
  /** First column stays in view when the table scrolls sideways (default on). */
  stickyFirst?: boolean;
  /** Label of the CSV button (default "Export CSV"). */
  csvLabel?: string;
  /** A Views menu: save the current sort, filters, columns and density under a name (kept in this browser). Default on. */
  savedViews?: boolean;
  /** "table" draws only the table (the page has its own search, filters and count). Default "full". */
  chrome?: "full" | "table";
  /** The page owns the selection (a controlled table). */
  selection?: { ids: Set<string>; onChange: (next: Set<string>) => void };
  /** A row the page marks as the cursor (its own j/k handler); the table scrolls it into view. */
  cursorIndex?: number;
  /** The page handles j, k, x and the arrows itself. */
  externalKeys?: boolean;
  /** Accessible name of a row checkbox (default "Select row 3"). */
  selectLabel?: (row: T) => string;
  selectAllLabel?: string;
}

const isInteractive = (el: EventTarget | null) => el instanceof HTMLElement && !!el.closest("a,button,input,select,textarea,summary,label,[role=button],[role=menuitem]");

function load<T>(key: string, cols: Column<T>[]): Prefs | null {
  try { return parsePrefs(window.localStorage.getItem(key), cols); } catch { return null; }
}

export function DataTable<T>(p: DataTableProps<T>) {
  const { columns, rows, tableId } = p;
  const router = useRouter();
  const userId = usePersona().profile?.user_id ?? null;
  const key = prefsKey(tableId, userId);
  const base = useMemo(() => defaultPrefs(columns, p.defaultSort ?? null), [columns, p.defaultSort]);
  const [prefs, setPrefs] = useState<Prefs>(base);
  const [loadedKey, setLoadedKey] = useState<string | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [ownSelected, setOwnSelected] = useState<Set<string>>(new Set());
  const selected = p.selection?.ids ?? ownSelected;
  const full = p.chrome !== "table";
  const phone = useIsPhone();
  const [views, setViews] = useState<SavedView[]>([]);
  const [viewName, setViewName] = useState("");
  const vKey = viewsKey(tableId, userId);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    try { setViews(parseViews(window.localStorage.getItem(vKey), columns)); } catch { setViews([]); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [vKey]);
  const storeViews = (next: SavedView[]) => { setViews(next); try { window.localStorage.setItem(vKey, JSON.stringify(next)); } catch { /* not remembered */ } };
  const commit = (next: Set<string>) => { if (p.selection) p.selection.onChange(next); else setOwnSelected(next); };
  const [openCards, setOpenCards] = useState<Set<string>>(new Set());
  const [scrollTop, setScrollTop] = useState(0);
  const [viewport, setViewport] = useState(600);
  const scrollRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLTableSectionElement>(null);
  const focusAfter = useRef(false);

  // Remembered preferences are read after mount (never during render: the server cannot see them).
  useEffect(() => {
    const stored = load(key, columns);
    const start = stored ?? base;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setPrefs((cur) => ({ ...start, query: p.initialQuery ?? cur.query })); setLoadedKey(key);
    if (stored && Object.keys(stored.filters).length) setFiltersOpen(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const update = (patch: Partial<Prefs>) => setPrefs((cur) => {
    const next = { ...cur, ...patch };
    if (loadedKey === key) { try { window.localStorage.setItem(key, JSON.stringify({ ...next, query: "" })); } catch { /* private mode: not remembered */ } }
    return next;
  });

  const ordered = useMemo(() => orderColumns(columns, prefs.order), [columns, prefs.order]);
  const hidden = useMemo(() => new Set(prefs.hidden), [prefs.hidden]);
  const visible = useMemo(() => ordered.filter((c) => !hidden.has(c.id)), [ordered, hidden]);
  const shown = useMemo(() => (rows ? sortRows(filterRows(rows, columns, prefs.query, prefs.filters), columns, prefs.sort) : []), [rows, columns, prefs.query, prefs.filters, prefs.sort]);
  const shownIds = useMemo(() => shown.map(p.rowId), [shown, p.rowId]);
  const card = useMemo(() => cardSplit(visible), [visible]);
  const filterCols = columns.filter((c) => c.filter);
  const chips = filterChips(columns, prefs.query, prefs.filters);
  const filtered = chips.length > 0;
  const compact = prefs.density === "compact";
  const stickyFirst = p.stickyFirst !== false;
  const virtual = shown.length >= VIRTUAL_FROM && !p.renderExpanded;
  const rowH = rowHeight(prefs.density);
  const win = virtual ? virtualWindow(shown.length, scrollTop, viewport, rowH) : { start: 0, end: shown.length, padTop: 0, padBottom: 0 };

  // Selection only keeps rows that are still shown.
  const live = useMemo(() => pruneSelection(selected, shownIds), [selected, shownIds]);
  const picked = useMemo(() => shownIds.filter((id) => live.has(id)), [shownIds, live]);
  const onSel = p.onSelectionChange;
  const pickedRows = useMemo(() => {
    const want = new Set(picked);
    return (rows ?? []).filter((r) => want.has(p.rowId(r)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [picked, rows]);
  const pickedKey = picked.join("\u0000");
  useEffect(() => { onSel?.(pickedKey ? pickedKey.split("\u0000") : []); }, [pickedKey, onSel]);
  const clearSel = () => commit(new Set());

  useEffect(() => {
    const el = scrollRef.current;
    if (el && el.clientHeight) setViewport(el.clientHeight);
  }, [virtual, shown.length]);

  const cursor = p.cursorIndex ?? -1;
  useEffect(() => {
    if (cursor < 0) return;
    const el = scrollRef.current;
    if (virtual && el) {
      const to = scrollToRow(cursor, el.scrollTop, el.clientHeight || viewport, rowH, 36);
      if (to != null) { el.scrollTop = to; setScrollTop(to); }
    } else bodyRef.current?.querySelector<HTMLElement>(`[data-row-index="${cursor}"]`)?.scrollIntoView({ block: "nearest" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cursor]);

  const open = (row: T) => {
    if (p.onRowOpen) p.onRowOpen(row);
    else if (p.rowHref) router.push(p.rowHref(row));
  };
  const clickable = !!(p.onRowOpen || p.rowHref);
  const intent = (row: T) => { if (p.rowHref) router.prefetch(p.rowHref(row)); p.onRowIntent?.(row); };

  function sortBy(c: Column<T>) {
    if (c.sortable === false) return;
    const cur = prefs.sort;
    update({ sort: cur?.id !== c.id ? { id: c.id, dir: "asc" } : cur.dir === "asc" ? { id: c.id, dir: "desc" } : null });
  }
  function download() {
    const url = URL.createObjectURL(new Blob(["﻿" + toCsv(shown, visible)], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url; a.download = `${p.csvName ?? tableId}.csv`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
  const clear = () => update({ query: "", filters: {} });

  // Keyboard: arrows (or j/k) move through the rows, Home/End jump, x selects, Enter opens.
  const at = Math.min(active, Math.max(0, shown.length - 1));
  useEffect(() => {
    if (!focusAfter.current) return;
    focusAfter.current = false;
    bodyRef.current?.querySelector<HTMLElement>(`[data-row-index="${at}"]`)?.focus();
  }, [at, active, scrollTop]);
  function goTo(n: number) {
    const i = Math.max(0, Math.min(shown.length - 1, n));
    focusAfter.current = true;
    setActive(i);
    const el = scrollRef.current;
    if (virtual && el) {
      const to = scrollToRow(i, el.scrollTop, el.clientHeight || viewport, rowH, 36);
      if (to != null) { el.scrollTop = to; setScrollTop(to); }
    }
  }
  function onKeyDown(e: KeyboardEvent<HTMLTableSectionElement>) {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const k = navKey(e.key, p.jkKeys !== false);
    if (!k || (isInteractive(e.target) && k !== "down" && k !== "up")) return;
    if (k === "select") { if (!p.selectable || !shown[at]) return; e.preventDefault(); commit(toggleId(live, shownIds[at])); return; }
    if (k === "open") { if (clickable && shown[at] && !isInteractive(e.target)) { e.preventDefault(); open(shown[at]); } return; }
    e.preventDefault();
    goTo(stepIndex(at, k, shown.length));
  }

  const noun = p.noun;
  const setFilter = (id: string, v: string) => { const f = { ...prefs.filters }; if (v) f[id] = v; else delete f[id]; update({ filters: f }); };
  const toolbar = (
    <div className="flex flex-wrap items-end gap-2" role="group" aria-label={`${p.label}: search and options`}>
      <div className="min-w-[12rem] flex-1 sm:max-w-sm">
        <Input className="min-h-11 md:min-h-0" type="search" aria-label={`Search ${noun.many}`} placeholder={`Search ${noun.many}`} value={prefs.query}
          onChange={(e) => update({ query: e.target.value })} />
      </div>
      {filterCols.length > 0 && (
        <Button className="min-h-11 md:min-h-0" aria-expanded={filtersOpen} onClick={() => setFiltersOpen((v) => !v)}>
          Filters{Object.keys(prefs.filters).length > 0 ? ` (${Object.keys(prefs.filters).length})` : ""}
        </Button>
      )}
      <label className="flex items-center gap-1 text-xs text-ink-muted md:hidden">
        <span className="sr-only">Sort by</span>
        <Select aria-label="Sort by" className="w-40 min-h-11" value={prefs.sort ? `${prefs.sort.id}:${prefs.sort.dir}` : ""}
          onChange={(e) => { const [id, dir] = e.target.value.split(":"); update({ sort: id ? { id, dir: dir === "desc" ? "desc" : "asc" } : null }); }}>
          <option value="">Sort: default</option>
          {columns.filter((c) => c.sortable !== false).flatMap((c) => [
            <option key={`${c.id}a`} value={`${c.id}:asc`}>{headerLabel(c)} ↑</option>,
            <option key={`${c.id}d`} value={`${c.id}:desc`}>{headerLabel(c)} ↓</option>,
          ])}
        </Select>
      </label>
      <div className="ml-auto flex flex-wrap items-center gap-2">
        {p.toolbar}
        {p.savedViews !== false && (
          <details className="relative" data-read-ok data-testid="dt-views">
            <summary className="inline-flex h-9 min-h-11 md:min-h-0 cursor-pointer list-none items-center rounded-md border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink hover:bg-surface-sunken">Views{views.length ? ` (${views.length})` : ""}</summary>
            <div className="absolute right-0 z-30 mt-1 w-64 space-y-2 rounded-lg border border-line bg-surface p-2 shadow-card">
              {views.length === 0 && <p className="px-2 text-xs text-ink-muted">No saved views yet. Set the sort, filters and columns, then save them under a name.</p>}
              <ul aria-label="Saved views">
                {views.map((v) => (
                  <li key={v.id} className="flex items-center gap-1">
                    <button type="button" data-read-ok aria-pressed={sameView(prefs, v.prefs)} onClick={() => { update({ ...v.prefs }); setFiltersOpen(Object.keys(v.prefs.filters).length > 0); }}
                      className={cx("min-h-9 flex-1 truncate rounded px-2 text-left text-sm hover:bg-surface-sunken", sameView(prefs, v.prefs) && "font-medium text-accent-strong")}>{v.name}</button>
                    <button type="button" data-read-ok aria-label={`Delete view ${v.name}`} onClick={() => storeViews(removeView(views, v.id))} className="rounded px-2 text-ink-muted hover:text-danger">×</button>
                  </li>
                ))}
              </ul>
              <form className="flex gap-1 border-t border-line pt-2" onSubmit={(e) => { e.preventDefault(); if (!viewName.trim()) return; storeViews(addView(views, viewName, prefs, `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`)); setViewName(""); }}>
                <Input aria-label="Name of this view" placeholder="Name this view" maxLength={40} value={viewName} onChange={(e) => setViewName(e.target.value)} />
                <Button type="submit" data-read-ok disabled={!viewName.trim()} className="max-md:min-h-11">Save view</Button>
              </form>
            </div>
          </details>
        )}
        <details className="relative hidden md:block">
          <summary className="inline-flex h-9 min-h-11 md:min-h-0 cursor-pointer list-none items-center rounded-md border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink hover:bg-surface-sunken">Columns</summary>
          <fieldset className="absolute right-0 z-30 mt-1 w-64 rounded-lg border border-line bg-surface p-2 shadow-card">
            <legend className="sr-only">Columns shown, and their order</legend>
            {ordered.map((c, i) => (
              <div key={c.id} className="flex min-h-8 items-center gap-1 px-2 text-sm text-ink">
                <label className="flex min-w-0 flex-1 items-center gap-2">
                  <input type="checkbox" checked={!hidden.has(c.id)} disabled={c.pinned}
                    onChange={(e) => update({ hidden: e.target.checked ? prefs.hidden.filter((h) => h !== c.id) : [...prefs.hidden, c.id] })} />
                  <span className="truncate">{c.header || c.id}</span>
                </label>
                <button type="button" data-read-ok aria-label={`Move ${c.header || c.id} up`} disabled={i === 0} className="rounded px-1 text-ink-muted hover:text-ink disabled:opacity-30"
                  onClick={() => update({ order: moveColumn(columns, prefs.order, c.id, -1) })}>↑</button>
                <button type="button" data-read-ok aria-label={`Move ${c.header || c.id} down`} disabled={i === ordered.length - 1} className="rounded px-1 text-ink-muted hover:text-ink disabled:opacity-30"
                  onClick={() => update({ order: moveColumn(columns, prefs.order, c.id, 1) })}>↓</button>
              </div>
            ))}
          </fieldset>
        </details>
        <div role="group" aria-label="Row density" className="hidden md:inline-flex">
          {(["comfortable", "compact"] as Density[]).map((d) => (
            <Button key={d} variant={prefs.density === d ? "primary" : "secondary"} aria-pressed={prefs.density === d}
              className={d === "comfortable" ? "min-h-11 rounded-r-none md:min-h-0" : "min-h-11 rounded-l-none border-l-0 md:min-h-0"} onClick={() => update({ density: d })}>
              {d === "comfortable" ? "Comfortable" : "Compact"}
            </Button>
          ))}
        </div>
        <Button className="min-h-11 md:min-h-0" onClick={download} disabled={!rows || shown.length === 0}>{p.csvLabel ?? "Export CSV"}</Button>
      </div>
    </div>
  );

  const selCol = !!p.selectable;
  const actCol = !!p.rowActions;
  const selAll = allSelected(live, shownIds);
  const firstLeft = selCol ? "left-10" : "left-0";
  const stick = (ci: number, head: boolean) => stickyFirst && ci === 0
    ? cx("sticky", firstLeft, head ? "z-20 bg-surface-sunken" : "z-[1] bg-inherit") : "";

  let body: ReactNode;
  if (p.error != null) body = <ErrorNotice error={p.error} />;
  else if (!rows) body = <SkeletonRows rows={5} label={`Loading ${noun.many}`} />;
  else if (rows.length === 0) body = p.empty ?? <EmptyState title={p.emptyText?.title ?? `No ${noun.many} yet`} body={p.emptyText?.body} />;
  else if (shown.length === 0) body = <EmptyState title="Nothing matches" body="Try a shorter search or clear the filters." action={<Button className="min-h-11 md:min-h-0" onClick={clear}>Clear filters</Button>} />;
  else {
    const pad = compact ? "py-1" : "py-2.5";
    const slice = shown.slice(win.start, win.end);
    const cols = visible.length + (selCol ? 1 : 0) + (actCol ? 1 : 0);
    body = (
      <>
        {!phone && <div ref={scrollRef} onScroll={virtual ? (e) => setScrollTop(e.currentTarget.scrollTop) : undefined}
          className={cx("hidden overflow-auto rounded-lg border border-line bg-surface sm:block", p.maxHeightClass ?? "max-h-[70vh]")} data-testid="dt-scroll" data-virtual={virtual ? "true" : undefined}>
          <table className="w-full border-collapse text-sm" aria-label={p.label} aria-rowcount={shown.length + 1}>
            <thead>
              <tr>
                {selCol && (
                  <th scope="col" className="sticky left-0 top-0 z-20 w-10 border-b border-line bg-surface-sunken px-3 py-2">
                    <input type="checkbox" aria-label={p.selectAllLabel ?? `Select all ${shown.length} shown`} checked={selAll} onChange={(e) => commit(e.target.checked ? new Set(shownIds) : new Set())} className="size-4" />
                  </th>
                )}
                {visible.map((c, ci) => {
                  const dir = prefs.sort?.id === c.id ? prefs.sort.dir : null;
                  return (
                    <th key={c.id} scope="col" aria-sort={dir ? (dir === "asc" ? "ascending" : "descending") : c.sortable === false ? undefined : "none"}
                      className={cx("sticky top-0 whitespace-nowrap border-b border-line bg-surface-sunken px-3 py-2 text-xs font-semibold text-ink-muted", ci === 0 && stickyFirst ? stick(ci, true) : "z-10", c.numeric ? "text-right" : "text-left")}>
                      {c.sortable === false ? headerLabel(c) : (
                        <button type="button" onClick={() => sortBy(c)} className="inline-flex items-center gap-1 hover:text-ink">
                          {headerLabel(c)}<span aria-hidden className="w-3 text-accent-strong">{dir === "asc" ? "↑" : dir === "desc" ? "↓" : ""}</span>
                        </button>
                      )}
                    </th>
                  );
                })}
                {actCol && <th scope="col" className="sticky right-0 top-0 z-20 w-10 border-b border-line bg-surface-sunken px-2 py-2"><span className="sr-only">Row actions</span></th>}
              </tr>
            </thead>
            <tbody ref={bodyRef} onKeyDown={p.externalKeys ? undefined : onKeyDown}>
              {virtual && win.padTop > 0 && <tr aria-hidden style={{ height: win.padTop }}><td colSpan={cols} /></tr>}
              {slice.map((r, k) => {
                const i = win.start + k;
                const id = p.rowId(r);
                const sel = p.activeId === id;
                const picks = live.has(id);
                return (
                  <Fragment key={id}>
                    <tr data-testid={p.rowTestId ?? "dt-row"} data-row-index={i} aria-rowindex={i + 2} tabIndex={i === at ? 0 : -1} aria-current={sel || i === p.cursorIndex ? "true" : undefined} aria-selected={selCol ? picks : undefined}
                      style={virtual ? { height: rowH } : undefined}
                      onPointerEnter={() => intent(r)} onFocus={() => intent(r)}
                      onClick={(e) => { setActive(i); if (clickable && !isInteractive(e.target)) open(r); }}
                      className={cx("outline-none focus-visible:bg-accent-soft", virtual && "[&>td]:truncate", clickable && "cursor-pointer", sel || picks ? "bg-accent-soft" : "bg-surface hover:bg-surface-sunken", i === p.cursorIndex && "ring-2 ring-inset ring-accent")}>
                      {selCol && (
                        <td className="sticky left-0 z-[1] w-10 border-b border-line bg-inherit px-3 align-middle">
                          <input type="checkbox" aria-label={p.selectLabel ? p.selectLabel(r) : `Select row ${i + 1}`} checked={picks} onChange={() => commit(toggleId(live, id))} className="size-4" />
                        </td>
                      )}
                      {visible.map((c, ci) => {
                        const content = c.cell ? c.cell(r) : displayText(c, r) || <span className="text-ink-faint">—</span>;
                        return (
                          <td key={c.id} className={cx("border-b border-line px-3 align-middle text-ink", pad, stick(ci, false), c.numeric && "text-right tabular-nums", c.className)}>
                            {ci === 0 && p.rowHref ? <Link href={p.rowHref(r)} className="font-medium text-ink hover:text-accent-strong hover:underline">{content}</Link> : content}
                          </td>
                        );
                      })}
                      {actCol && (
                        <td className="sticky right-0 z-[1] w-10 border-b border-line bg-inherit px-1 align-middle">
                          <Menu label={`Actions for row ${i + 1}`} align="end" items={p.rowActions!(r)}
                            buttonLabel={<span aria-hidden className="px-1.5 text-base leading-none">⋯</span>} buttonClassName="size-8 hover:bg-surface-sunken" />
                        </td>
                      )}
                    </tr>
                    {p.renderExpanded && p.expandedIds?.has(id) && (
                      <tr><td colSpan={cols} className="space-y-3 border-b border-line bg-surface-sunken/50 px-3 pb-3 pt-1">{p.renderExpanded(r)}</td></tr>
                    )}
                  </Fragment>
                );
              })}
              {virtual && win.padBottom > 0 && <tr aria-hidden style={{ height: win.padBottom }}><td colSpan={cols} /></tr>}
            </tbody>
          </table>
        </div>}
        {phone && <ul className="space-y-2 sm:hidden" aria-label={p.label}>
          {shown.slice(0, virtual ? 100 : undefined).map((r) => {
            const id = p.rowId(r);
            const [head, ...rest] = card.main;
            const isOpen = openCards.has(id);
            const val = (c: Column<T>) => (c.card ? c.card(r) : c.cell ? c.cell(r) : displayText(c, r) || "—");
            const inner = (
              <>
                <div className="font-medium text-ink">{head && val(head)}</div>
                <dl className="mt-1 space-y-0.5 text-sm">
                  {rest.map((c) => (
                    <div key={c.id} className="flex justify-between gap-3">
                      <dt className="text-ink-muted">{headerLabel(c)}</dt>
                      <dd className={cx("min-w-0 text-ink", c.numeric && "tabular-nums")}>{val(c)}</dd>
                    </div>
                  ))}
                </dl>
              </>
            );
            const box = "block min-h-11 min-w-0 flex-1 rounded-lg border border-line bg-surface px-4 py-3 shadow-card text-left";
            return (
              <li key={id} data-testid={p.rowTestId ?? "dt-card"} className="min-w-0" onPointerEnter={() => intent(r)} onFocus={() => intent(r)}>
                <div className="flex items-stretch gap-2">
                  {selCol && <input type="checkbox" aria-label={p.selectLabel ? p.selectLabel(r) : `Select ${noun.one}`} checked={live.has(id)} onChange={() => commit(toggleId(live, id))} className="mt-4 size-5 shrink-0" />}
                  {p.rowHref ? <Link href={p.rowHref(r)} className={box}>{inner}</Link>
                    : p.onRowOpen ? <button type="button" className={box} onClick={() => open(r)}>{inner}</button>
                    : <div className={box}>{inner}</div>}
                  {card.more.length > 0 && (
                    <button type="button" aria-expanded={isOpen} aria-label={isOpen ? "Show less" : "Show more"} data-testid="dt-card-expand"
                      onClick={() => setOpenCards((s) => toggleId(s, id))}
                      className="inline-flex min-h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-line bg-surface text-ink-muted">
                      <span aria-hidden>{isOpen ? "−" : "+"}</span>
                    </button>
                  )}
                </div>
                {isOpen && card.more.length > 0 && (
                  <dl className="mt-1 space-y-0.5 rounded-lg border border-line bg-surface-sunken/50 p-3 text-sm" data-testid="dt-card-more">
                    {card.more.map((c) => (
                      <div key={c.id} className="flex justify-between gap-3">
                        <dt className="text-ink-muted">{headerLabel(c)}</dt>
                        <dd className={cx("min-w-0 text-ink", c.numeric && "tabular-nums")}>{val(c)}</dd>
                      </div>
                    ))}
                  </dl>
                )}
                {p.rowActions && <div className="mt-1 flex justify-end"><Menu label={`Actions for ${noun.one}`} align="end" items={p.rowActions(r)} buttonLabel={<span className="px-2 text-sm">Actions</span>} buttonClassName="min-h-11 rounded-md border border-line bg-surface" /></div>}
                {p.cardFooter?.(r)}
                {p.renderExpanded && p.expandedIds?.has(id) && <div className="mt-1 space-y-3 rounded-lg border border-line bg-surface-sunken/50 p-3">{p.renderExpanded(r)}</div>}
              </li>
            );
          })}
          {virtual && shown.length > 100 && <li className="px-1 text-sm text-ink-muted">Showing the first 100 of {shown.length}. Search or filter to narrow the list.</li>}
        </ul>}
      </>
    );
  }

  const hasRows = !!rows && rows.length > 0 && p.error == null;
  return (
    <div className="min-w-0 space-y-3" data-testid={p.testId ?? `dt-${tableId}`}>
      {p.above}
      {hasRows && full && toolbar}
      {hasRows && full && filtersOpen && filterCols.length > 0 && (
        <div className="grid gap-2 rounded-lg border border-line bg-surface p-3 sm:grid-cols-2 lg:grid-cols-4" role="group" aria-label="Filter by column">
          {filterCols.map((c) => (
            <label key={c.id} className="block text-xs font-medium text-ink">
              <span className="mb-1 block">{c.header}</span>
              {c.filter === "select" ? (
                <Select className="min-h-11 md:min-h-0" aria-label={`Filter ${c.header}`} value={prefs.filters[c.id] ?? ""} onChange={(e) => setFilter(c.id, e.target.value)}>
                  <option value="">All</option>
                  {distinctValues(rows ?? [], c).map((v) => <option key={v} value={v}>{v}</option>)}
                </Select>
              ) : (
                <Input className="min-h-11 md:min-h-0" aria-label={`Filter ${c.header}`} value={prefs.filters[c.id] ?? ""} onChange={(e) => setFilter(c.id, e.target.value)} />
              )}
            </label>
          ))}
        </div>
      )}
      {hasRows && full && filtered && (
        <ul className="flex flex-wrap gap-1.5" aria-label="Active filters" data-testid="dt-chips">
          {chips.map((ch) => (
            <li key={ch.key}>
              <button type="button" data-read-ok onClick={() => { const n = removeChip(prefs.query, prefs.filters, ch.key); update(n); }} aria-label={`Remove filter ${ch.label}`}
                className="inline-flex min-h-11 items-center gap-1.5 rounded-full border border-line bg-surface-sunken px-3 text-sm text-ink hover:border-line-strong md:min-h-0 md:py-1">
                {ch.label}<span aria-hidden className="text-ink-muted">×</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {hasRows && picked.length > 0 && p.bulkBar && (
        <div role="region" aria-label="Bulk actions" data-testid="dt-bulk" className="sticky top-2 z-30 flex flex-wrap items-center gap-3 rounded-lg border border-accent bg-accent-soft p-3 shadow-card">
          <p className="text-sm font-medium text-ink"><span data-testid="dt-selected-count">{picked.length}</span> selected</p>
          {p.bulkBar(picked, clearSel, pickedRows)}
          <Button size="sm" variant="ghost" className="ml-auto" onClick={clearSel}>Clear selection</Button>
        </div>
      )}
      {hasRows && full && (
        <p className="text-sm text-ink-muted" role="status" data-testid="dt-count">
          {countLabel(shown.length, rows.length, noun)}
          {filtered && <> · <button type="button" className="inline-flex min-h-11 items-center text-accent-strong underline md:min-h-0" onClick={clear}>Clear filters</button></>}
        </p>
      )}
      {hasRows && <p className="sr-only" aria-live="polite" data-testid="dt-announce">{announce(shown.length, rows.length, noun)}</p>}
      {body}
    </div>
  );
}
