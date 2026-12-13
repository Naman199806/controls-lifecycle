"use client";
/**
 * The one table (brief 181): every list of machines, parts, stops and review items sorts, filters, pages, exports
 * and remembers itself the same way. Sort by any column, a search box plus per-column filters, sticky header,
 * column chooser, compact/comfortable rows, CSV of exactly what is shown, arrow-key row navigation (Enter opens),
 * row click opens the record, and below `md` the rows become cards with the three most important columns.
 * Sort, filters, hidden columns and density are remembered per table per user in this browser (a local preference).
 * Loading, error and empty states are built in. Read-only: it never writes anywhere but localStorage.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { ErrorNotice } from "../error-notice";
import { Button, EmptyState, Input, Select, cx } from "../primitives";
import {
  countLabel, defaultPrefs, displayText, distinctValues, filterRows, headerLabel, parsePrefs, phoneColumns, prefsKey,
  sortRows, toCsv, type Column, type Density, type Prefs, type Sort,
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
  /** A second line under a row (spares: why). */
  renderExpanded?: (row: T) => ReactNode;
  expandedIds?: Set<string>;
  /** Under a phone card. */
  cardFooter?: (row: T) => ReactNode;
  /** Column that names the row on a card (default: the first shown). */
  testId?: string;
  /** j and k move between rows (default on). Off when the page has its own j/k. */
  jkKeys?: boolean;
  /** Search text to start with (a deep link); wins over the remembered search. */
  initialQuery?: string;
  maxHeightClass?: string;
}

const isInteractive = (el: EventTarget | null) => el instanceof HTMLElement && !!el.closest("a,button,input,select,textarea,summary,label,[role=button]");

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

  const hidden = useMemo(() => new Set(prefs.hidden), [prefs.hidden]);
  const visible = useMemo(() => columns.filter((c) => !hidden.has(c.id)), [columns, hidden]);
  const shown = useMemo(() => (rows ? sortRows(filterRows(rows, columns, prefs.query, prefs.filters), columns, prefs.sort) : []), [rows, columns, prefs.query, prefs.filters, prefs.sort]);
  const cardCols = useMemo(() => phoneColumns(visible, new Set()), [visible]);
  const filterCols = columns.filter((c) => c.filter);
  const filtered = !!prefs.query.trim() || Object.keys(prefs.filters).length > 0;
  const compact = prefs.density === "compact";

  const open = (row: T) => {
    if (p.onRowOpen) p.onRowOpen(row);
    else if (p.rowHref) router.push(p.rowHref(row));
  };
  const clickable = !!(p.onRowOpen || p.rowHref);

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

  // Keyboard: arrows (or j/k) move through the rows, Home/End jump, Enter opens.
  const at = Math.min(active, Math.max(0, shown.length - 1));
  useEffect(() => {
    if (!focusAfter.current) return;
    focusAfter.current = false;
    bodyRef.current?.querySelector<HTMLElement>(`[data-row-index="${at}"]`)?.focus();
  }, [at, active]);
  function onKeyDown(e: KeyboardEvent<HTMLTableSectionElement>) {
    if (e.metaKey || e.ctrlKey || e.altKey || isInteractive(e.target) && e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const go = (n: number) => { e.preventDefault(); focusAfter.current = true; setActive(Math.max(0, Math.min(shown.length - 1, n))); };
    if (e.key === "ArrowDown" || (e.key === "j" && p.jkKeys !== false)) go(at + 1);
    else if (e.key === "ArrowUp" || (e.key === "k" && p.jkKeys !== false)) go(at - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(shown.length - 1);
    else if ((e.key === "Enter" || e.key === " ") && clickable && shown[at] && !isInteractive(e.target)) { e.preventDefault(); open(shown[at]); }
  }

  const noun = p.noun;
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
        <details className="relative hidden md:block">
          <summary className="inline-flex h-9 min-h-11 md:min-h-0 cursor-pointer list-none items-center rounded-md border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink hover:bg-surface-sunken">Columns</summary>
          <fieldset className="absolute right-0 z-20 mt-1 w-56 rounded-lg border border-line bg-surface p-2 shadow-card">
            <legend className="sr-only">Columns shown</legend>
            {columns.map((c) => (
              <label key={c.id} className="flex min-h-8 items-center gap-2 px-2 text-sm text-ink">
                <input type="checkbox" checked={!hidden.has(c.id)} disabled={c.pinned}
                  onChange={(e) => update({ hidden: e.target.checked ? prefs.hidden.filter((h) => h !== c.id) : [...prefs.hidden, c.id] })} />
                {c.header}
              </label>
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
        <Button className="min-h-11 md:min-h-0" onClick={download} disabled={!rows || shown.length === 0}>Export CSV</Button>
      </div>
    </div>
  );

  let body: ReactNode;
  if (p.error != null) body = <ErrorNotice error={p.error} />;
  else if (!rows) body = <SkeletonRows rows={5} label={`Loading ${noun.many}`} />;
  else if (rows.length === 0) body = p.empty ?? <EmptyState title={p.emptyText?.title ?? `No ${noun.many} yet`} body={p.emptyText?.body} />;
  else if (shown.length === 0) body = <EmptyState title="Nothing matches" body="Try a shorter search or clear the filters." action={<Button className="min-h-11 md:min-h-0" onClick={clear}>Clear filters</Button>} />;
  else {
    const pad = compact ? "py-1" : "py-2.5";
    body = (
      <>
        <div className={cx("hidden overflow-auto rounded-lg border border-line bg-surface md:block", p.maxHeightClass ?? "max-h-[70vh]")} data-testid="dt-scroll">
          <table className="w-full border-collapse text-sm" aria-label={p.label} aria-rowcount={shown.length}>
            <thead>
              <tr>
                {visible.map((c) => {
                  const dir = prefs.sort?.id === c.id ? prefs.sort.dir : null;
                  return (
                    <th key={c.id} scope="col" aria-sort={dir ? (dir === "asc" ? "ascending" : "descending") : c.sortable === false ? undefined : "none"}
                      className={cx("sticky top-0 z-10 whitespace-nowrap border-b border-line bg-surface-sunken px-3 py-2 text-xs font-semibold uppercase tracking-wide text-ink-muted", c.numeric ? "text-right" : "text-left")}>
                      {c.sortable === false ? headerLabel(c) : (
                        <button type="button" onClick={() => sortBy(c)} className="inline-flex items-center gap-1 uppercase tracking-wide hover:text-ink">
                          {headerLabel(c)}<span aria-hidden className="w-3 text-accent-strong">{dir === "asc" ? "↑" : dir === "desc" ? "↓" : ""}</span>
                        </button>
                      )}
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody ref={bodyRef} onKeyDown={onKeyDown}>
              {shown.map((r, i) => {
                const id = p.rowId(r);
                const sel = p.activeId === id;
                return (
                  <Fragment key={id}>
                    <tr data-testid="dt-row" data-row-index={i} tabIndex={i === at ? 0 : -1} aria-current={sel ? "true" : undefined}
                      onClick={(e) => { setActive(i); if (clickable && !isInteractive(e.target)) open(r); }}
                      className={cx("outline-none focus-visible:bg-accent-soft", clickable && "cursor-pointer", sel ? "bg-accent-soft" : "hover:bg-surface-sunken")}>
                      {visible.map((c, ci) => {
                        const content = c.cell ? c.cell(r) : displayText(c, r) || <span className="text-ink-faint">—</span>;
                        return (
                          <td key={c.id} className={cx("border-b border-line px-3 align-middle text-ink", pad, c.numeric && "text-right tabular-nums", c.className)}>
                            {ci === 0 && p.rowHref ? <Link href={p.rowHref(r)} className="font-medium text-ink hover:text-accent-strong hover:underline">{content}</Link> : content}
                          </td>
                        );
                      })}
                    </tr>
                    {p.renderExpanded && p.expandedIds?.has(id) && (
                      <tr><td colSpan={visible.length} className="space-y-3 border-b border-line bg-surface-sunken/50 px-3 pb-3 pt-1">{p.renderExpanded(r)}</td></tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
        <ul className="space-y-2 md:hidden" aria-label={p.label}>
          {shown.map((r) => {
            const id = p.rowId(r);
            const [head, ...rest] = cardCols;
            const inner = (
              <>
                <div className="font-medium text-ink">{head && (head.card ? head.card(r) : head.cell ? head.cell(r) : displayText(head, r) || "—")}</div>
                <dl className="mt-1 space-y-0.5 text-sm">
                  {rest.map((c) => (
                    <div key={c.id} className="flex justify-between gap-3">
                      <dt className="text-ink-muted">{headerLabel(c)}</dt>
                      <dd className={cx("min-w-0 text-ink", c.numeric && "tabular-nums")}>{c.card ? c.card(r) : c.cell ? c.cell(r) : displayText(c, r) || "—"}</dd>
                    </div>
                  ))}
                </dl>
              </>
            );
            const box = "block min-h-11 rounded-lg border border-line bg-surface px-4 py-3 shadow-card text-left w-full";
            return (
              <li key={id} data-testid="dt-card">
                {p.rowHref ? <Link href={p.rowHref(r)} className={box}>{inner}</Link>
                  : p.onRowOpen ? <button type="button" className={box} onClick={() => open(r)}>{inner}</button>
                  : <div className={box}>{inner}</div>}
                {p.cardFooter?.(r)}
                {p.renderExpanded && p.expandedIds?.has(id) && <div className="mt-1 space-y-3 rounded-lg border border-line bg-surface-sunken/50 p-3">{p.renderExpanded(r)}</div>}
              </li>
            );
          })}
        </ul>
      </>
    );
  }

  const hasRows = !!rows && rows.length > 0 && p.error == null;
  return (
    <div className="min-w-0 space-y-3" data-testid={p.testId ?? `dt-${tableId}`}>
      {hasRows && toolbar}
      {hasRows && filtersOpen && filterCols.length > 0 && (
        <div className="grid gap-2 rounded-lg border border-line bg-surface p-3 sm:grid-cols-2 lg:grid-cols-4" role="group" aria-label="Filter by column">
          {filterCols.map((c) => (
            <label key={c.id} className="block text-xs font-medium text-ink">
              <span className="mb-1 block">{c.header}</span>
              {c.filter === "select" ? (
                <Select className="min-h-11 md:min-h-0" aria-label={`Filter ${c.header}`} value={prefs.filters[c.id] ?? ""}
                  onChange={(e) => { const f = { ...prefs.filters }; if (e.target.value) f[c.id] = e.target.value; else delete f[c.id]; update({ filters: f }); }}>
                  <option value="">All</option>
                  {distinctValues(rows ?? [], c).map((v) => <option key={v} value={v}>{v}</option>)}
                </Select>
              ) : (
                <Input className="min-h-11 md:min-h-0" aria-label={`Filter ${c.header}`} value={prefs.filters[c.id] ?? ""}
                  onChange={(e) => { const f = { ...prefs.filters }; if (e.target.value) f[c.id] = e.target.value; else delete f[c.id]; update({ filters: f }); }} />
              )}
            </label>
          ))}
        </div>
      )}
      {hasRows && (
        <p className="text-sm text-ink-muted" role="status" data-testid="dt-count">
          {countLabel(shown.length, rows.length, noun)}
          {filtered && <> · <button type="button" className="inline-flex min-h-11 items-center text-accent-strong underline md:min-h-0" onClick={clear}>Clear filters</button></>}
        </p>
      )}
      {body}
    </div>
  );
}
