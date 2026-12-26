"use client";
/**
 * Tickets (brief 195): the plant's shared list. Open and Closed tabs with counts, filters with counts, saved views,
 * sort, bulk change with one undo, and the keyboard (brief 237). Every row shows number, title, kind, status, owner and assignees, comments, files and age.
 * Everyone in the plant sees every ticket except Restricted ones. Racklore's own tickets: nothing here writes to a CMMS.
 */
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { DataTable, type Column as TableColumn } from "@/components/ui/data-table";
import { Chip } from "@/components/ui/page-parts";
import { Button, ButtonLink, Card, cx, EmptyState, Input, PageHeader, Select } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { PageSkeleton } from "@/components/ui/skeleton";
import { useAccessView } from "@/features/access";
import { AreaFilter, useScopeText } from "@/features/line-areas/area-filter";
import { useLineArea, useLineParam } from "@/features/line-areas/use-line-area";
import { usePersona } from "@/features/personas/persona-provider";
import { getView, type Extra } from "@/features/ticket-views/api";
// Imported directly: a bar that loads after the first pick shifts the table and swallows the next checkbox click.
import { BulkBar, UndoBar, type FocusWanted } from "@/features/ticket-views/bulk-bar";
import {
  applyView, COLUMNS, keyAction, linkedPlace, matchesPreset, moveCursor, NO_PRESET, presetActive, sameView, SLA_LABEL, slaState,
  starterViews, type Column, type ViewConfig,
} from "@/features/ticket-views/logic";
import dynamic from "next/dynamic";
import type { EditTarget } from "@/features/bulk/edit-dialog";
/* Opens only after a bulk selection: loaded on demand to keep /tickets inside its first-load budget (docs/perf.md). */
const BulkEditDialog = dynamic(() => import("@/features/bulk/edit-dialog").then((m) => m.BulkEditDialog), { ssr: false });
import { buildTicketTarget } from "@/features/bulk/ticket-target";
import { useBulk } from "@/features/ticket-views/use-bulk";
import { useCurrentView, useListExtras, useTicketViews } from "@/features/ticket-views/use-views";
import { ViewsBar } from "@/features/ticket-views/views-bar";
import { Avatar, KindBadge, PeopleStack, PriorityBadge, StatusBadge } from "./bits";
import {
  activeFilterCount, ageText, facetCounts, isClosed, isOverdue, KIND_LABEL, matches, overdueCount, PRIORITY_LABEL,
  sortTickets, STATUS_LABEL, tabCounts, ticketsToCsv, type Dim,
} from "./logic";
import { warmGet } from "@/lib/api/warm";
import { SERVER_MODE } from "./server-store";
import { useFilters, useNotices, useNowMs, usePeople, usePlaces, useSort, useTickets, useToday, useViewer } from "./store";
import {
  NO_FILTERS, PRIORITIES, STATUSES, TICKET_KINDS, UNASSIGNED,
  type Filters, type SortKey, type Ticket, type TicketKind,
} from "./types";

export function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function ReadOnlyNote() {
  return (
    <p className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink-muted">
      Tickets made here are Racklore&apos;s own. We never write to your CMMS: download the CSV and import it there, or{" "}
      <Link href="/work-orders/import" className="text-accent-strong underline-offset-2 hover:underline">import your CMMS history</Link> into Racklore.
    </p>
  );
}

const SORTS: [SortKey, string][] = [["smart", "Overdue first"], ["newest", "Newest"], ["oldest", "Oldest"], ["updated", "Recently updated"], ["priority", "Priority"], ["due", "Due date"]];

export function TicketsView({ scope }: { scope?: { lineId?: string; machineId?: string; title?: string; kind?: TicketKind } }) {
  const scopeLine = scope?.lineId, scopeMachine = scope?.machineId, scopeKind = scope?.kind;
  const { ready, tickets, act, error, loadSamples } = useTickets();
  const { profile } = usePersona();
  const viewer = useViewer();
  const people = usePeople();
  const places = usePlaces();
  const [kept, setFilters] = useFilters();
  // Brief 346: the line of an area is in the address, so a link opens the same view.
  const [linkedLine, setLinkedLine] = useLineParam();
  const filters = useMemo(() => (linkedLine && !scope ? { ...kept, line: linkedLine } : kept), [kept, linkedLine, scope]);
  const [sort, setSort] = useSort();
  const saved = useTicketViews();
  const [{ preset, columns }, setCurrent] = useCurrentView();
  const access = useAccessView();
  const extras = useListExtras(tickets);
  const bulk = useBulk(tickets, act);
  const [editTarget, setEditTarget] = useState<EditTarget | null>(null);
  const latest = useRef(tickets);
  useEffect(() => { latest.current = tickets; }, [tickets]);
  const [cursor, setCursor] = useState(-1);
  const [focus, setFocus] = useState<FocusWanted | null>(null);
  const { notices, unread, markRead } = useNotices();
  const [tab, setTab] = useState<"open" | "closed">("open");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const search = useRef<HTMLInputElement>(null);
  const today = useToday();
  const me = useMemo(() => ({ id: viewer.id }), [viewer.id]);
  const nowMs = useNowMs();
  const ctx = useMemo(() => ({ today, now: nowMs, viewer, due: (id: string) => extras.get(id)?.sla_due_at }), [today, nowMs, viewer, extras]);

  // Keyboard: "/" jumps to search, Escape clears the selection. Typing in a field is never hijacked.
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      const typing = !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
      if (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); search.current?.focus(); }
      if (e.key === "Escape") { setSelected(new Set()); setFocus(null); }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  // Brief 346: once one line is picked, its area filter applies to the list and every count on the page.
  const areaLine = scopeMachine ? null : scopeLine ?? (filters.line || null);
  const areas = useLineArea(areaLine);
  const scopeText = useScopeText();
  const areaScope = areas.scope;
  const only = areaScope ? scopeText(areaScope) : null;
  const inScope = tickets.filter((t) => (!scopeLine || t.line_id === scopeLine) && (!scopeMachine || t.machine_id === scopeMachine) && (!scopeKind || t.kind === scopeKind)
    && (!areaScope || (t.line_id === areaLine && areaScope.holds(t.machine_id))));
  const inPreset = useMemo(() => inScope.filter((x) => matchesPreset(x, preset, ctx)), [inScope, preset, ctx]);
  const afterFilters = useMemo(() => applyView(inScope, filters, preset, ctx), [inScope, filters, preset, ctx]);
  const counts = useMemo(() => tabCounts(afterFilters), [afterFilters]);
  const shown = useMemo(() => sortTickets(afterFilters.filter((t) => (tab === "closed") === isClosed(t)), today, sort), [afterFilters, tab, today, sort]);
  const ids = shown.map((t) => t.id);
  const picked = [...selected].filter((id) => ids.includes(id));
  // Once the list is changed by hand it is no longer the linked view: a reload must not put the view back over it.
  const dropLink = () => { if (!scope && window.location.search.includes("view=")) window.history.replaceState(null, "", "/tickets"); };
  const set = (patch: Partial<Filters>) => {
    dropLink();
    if (!scope && "line" in patch && (patch.line || "") !== (linkedLine ?? "")) setLinkedLine(patch.line || null);
    setFilters({ ...filters, ...patch }); setSelected(new Set()); bulk.clear();
    if (patch === NO_FILTERS) setCurrent({ preset: NO_PRESET, columns });
    if (patch.status) setTab(patch.status === "done" || patch.status === "verified" ? "closed" : "open");
  };

  const options = useMemo(() => {
    const line = new Map<string, string>(), machine = new Map<string, string>(), team = new Set<string>(), label = new Set<string>();
    for (const p of places.data ?? []) { line.set(p.line_id, p.line); machine.set(p.machine_id, p.machine); }
    for (const t of inScope) {
      if (t.line_id) line.set(t.line_id, t.line_name ?? t.line_id);
      if (t.machine_id) machine.set(t.machine_id, t.machine_name ?? t.machine_id);
      if (t.team) team.add(t.team);
      t.labels.forEach((l) => label.add(l));
    }
    return { line, machine, team: [...team].sort(), label: [...label].sort() };
  }, [inScope, places.data]);

  const toggle = (id: string) => { setFocus(null); setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; }); };
  const starters = starterViews(access?.department ?? null, scope ? null : profile?.home_line_id ?? null);
  const starterCounts = new Map(starters.map((v) => [v.id, applyView(inScope, v.config.filters, v.config.preset, ctx).filter((x) => !isClosed(x)).length]));
  const applyConfig = (id: string, c: ViewConfig) => {
    if (!scope && (c.filters.line || linkedLine)) setLinkedLine(c.filters.line || null);
    setFilters(c.filters); setSort(c.sort); setCurrent({ preset: c.preset, columns: c.columns });
    setTab("open"); setSelected(new Set()); setCursor(-1); bulk.clear();
    if (!scope) window.history.replaceState(null, "", `/tickets?view=${encodeURIComponent(id)}`);
  };

  // A shared link (?view=…) opens its view once, when the views and the person are known.
  const linked = useRef(false);
  useEffect(() => {
    if (linked.current || scope || !ready || !profile || !saved.ready) return;
    const id = new URLSearchParams(window.location.search).get("view");
    if (id?.startsWith("starter:") && !access) return;
    linked.current = true;
    if (!id) return;
    const found = [...starters, ...saved.views].find((v) => v.id === id);
    if (found) queueMicrotask(() => applyConfig(id, found.config));
    else if (SERVER_MODE && !id.startsWith("starter:")) void getView(id).then((v) => applyConfig(id, v.config), () => { /* gone: the list stays as it was */ });
  });

  // j/k move, x selects, a assigns, l labels, e closes: on the selection, or on the row under the cursor.
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      const typing = !!el && (el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable || (el.tagName === "INPUT" && (el as HTMLInputElement).type !== "checkbox"));
      const action = keyAction(e, typing);
      if (!action || !ids.length) return;
      e.preventDefault();
      const at = Math.min(cursor, ids.length - 1);
      if (action === "down" || action === "up") { setCursor(at < 0 ? 0 : moveCursor(at, action === "down" ? 1 : -1, ids.length)); return; }
      const here = at < 0 ? null : ids[at];
      if (action === "select") { if (here) toggle(here); return; }
      if (!picked.length) { if (!here) return; setSelected(new Set([here])); }
      setFocus((f) => ({ field: action, n: (f?.n ?? 0) + 1 }));
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  });

  if (!ready || !profile) return <PageSkeleton label="Loading tickets" heading />;

  const count = (dim: Dim) => facetCounts(inPreset, filters, dim, today, me);
  const sel = (dim: Dim, label: string, all: string, entries: [string, string][], extra: [string, string][] = []) => {
    const c = count(dim);
    return (
      <label className="block min-w-0">
        <span className="mb-1 block text-xs font-medium text-ink">{label}</span>
        <Select aria-label={label} value={filters[dim]} onChange={(e) => set({ [dim]: e.target.value } as Partial<Filters>)}>
          <option value="">{all} ({[...c.values()].reduce((a, b) => a + b, 0)})</option>
          {[...extra, ...entries].map(([v, name]) => <option key={v} value={v}>{name} ({c.get(v) ?? 0})</option>)}
        </Select>
      </label>
    );
  };
  const filtered = activeFilterCount(filters) > 0 || presetActive(preset);
  const lateAll = overdueCount(inPreset, filters, today, me);
  const mineCount = inPreset.filter((t) => matches(t, { ...filters, mine: true }, today, me) && !isClosed(t)).length;
  const followCount = inPreset.filter((t) => matches(t, { ...filters, following: true }, today, me) && !isClosed(t)).length;
  const sortedEntries = (m: Map<string, string>): [string, string][] => [...m.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  const ownerEntries: [string, string][] = people.map((p) => [p.id, p.name]);

  const newHref = (scope?.machineId ? `/tickets/new?machine=${encodeURIComponent(scope.machineId)}` : "/tickets/new") + (scopeKind ? `${scope?.machineId ? "&" : "?"}kind=${scopeKind}` : "");
  const open = counts.open;

  return (
    <div className="space-y-4">
      <PageHeader title={scope?.title ?? "Tickets"}
        description={`${only ? `${only}: ` : ""}${open} open · ${inScope.filter((t) => isOverdue(t, today)).length} overdue · ${inScope.filter((t) => !t.assignees.length && !isClosed(t)).length} with no assignee`}
        actions={<>
          <Button onClick={() => download(`tickets-${today}.csv`, ticketsToCsv(shown))} disabled={!shown.length}>Download CSV</Button>
          {scopeKind && <ButtonLink href="/tickets">All tickets</ButtonLink>}
          {!scopeKind && <ButtonLink href="/tickets/teams">Teams</ButtonLink>}
          <ButtonLink href={newHref} variant="primary">{scopeKind ? "New work order" : "New ticket"}</ButtonLink>
        </>} />
      <ReadOnlyNote />
      <AreaFilter state={areas} className="mb-0" />

      {unread > 0 && !scope && (
        <Card>
          <div role="region" aria-label="Updates" className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-sm">
            <p className="font-medium text-ink"><span data-testid="unread-count">{unread}</span> new {unread === 1 ? "update" : "updates"} on tickets you follow</p>
            <ul className="flex flex-1 flex-wrap gap-x-4 gap-y-1">
              {notices.filter((n) => !n.read).slice(0, 3).map((n) => (
                <li key={n.id}><Link className="text-accent-strong hover:underline" href={`/tickets/${encodeURIComponent(n.ticket_id)}`} onClick={() => markRead(n.ticket_id)}>{n.number}</Link> <span className="text-ink-muted">{n.text}</span></li>
              ))}
            </ul>
            <Button size="sm" variant="ghost" onClick={() => markRead()}>Mark all read</Button>
            <span className="basis-full text-xs text-ink-muted">Email and Teams alerts are a preview: nothing is sent from the demo.</span>
          </div>
        </Card>
      )}

      <Card>
        <div className="space-y-3 p-4">
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-ink">Search</span>
            <Input ref={search} type="search" aria-label="Search tickets" placeholder="A number like #1042, a machine, a word…  (press / to search)" value={filters.q} maxLength={100}
              onChange={(e) => set({ q: e.target.value })} />
          </label>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            {sel("status", "Status", "Any status", STATUSES.map((s) => [s, STATUS_LABEL[s]] as [string, string]))}
            {!scopeKind && sel("kind", "Kind", "Any kind", TICKET_KINDS.map((k) => [k, KIND_LABEL[k]] as [string, string]))}
            {sel("owner", "Owner", "Any owner", ownerEntries)}
            {sel("assignee", "Assignee", "Anyone", ownerEntries, [[UNASSIGNED, "No assignee"]])}
            {sel("priority", "Priority", "Any priority", PRIORITIES.map((p) => [p, PRIORITY_LABEL[p]] as [string, string]))}
            {sel("team", "Team", "Any team", options.team.map((t) => [t, t] as [string, string]))}
            {sel("label", "Label", "Any label", options.label.map((l) => [l, l] as [string, string]))}
            {!scope?.lineId && sel("line", "Line", "All lines", sortedEntries(options.line))}
            {!scope?.machineId && sel("machine", "Machine", "All machines", sortedEntries(options.machine))}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Chip on={filters.mine} onClick={() => set({ mine: !filters.mine })} count={mineCount}>Mine</Chip>
            <Chip on={filters.following} onClick={() => set({ following: !filters.following })} count={followCount}>Following</Chip>
            <Chip on={filters.overdue} onClick={() => set({ overdue: !filters.overdue })} count={lateAll}>Overdue</Chip>
            {filtered && <Button size="sm" variant="ghost" onClick={() => set(NO_FILTERS)}>Clear filters</Button>}
            <label className="ml-auto flex items-center gap-2 text-xs text-ink-muted">Sort
              <Select aria-label="Sort" className="w-44" value={sort} onChange={(e) => { dropLink(); setSort(e.target.value as SortKey); }}>
                {SORTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </Select>
            </label>
          </div>
          <ViewsBar starters={starters} views={saved.views} counts={starterCounts} columns={columns} error={saved.error}
            isOn={(c) => sameView(c, filters, preset)} onApply={applyConfig} canSave={filtered || sort !== "smart" || columns.length < COLUMNS.length}
            onColumns={(c) => { dropLink(); setCurrent({ preset, columns: c }); }}
            onSave={(name, scope) => void saved.save(name, scope, { filters, preset, sort, columns })} onDelete={(id) => void saved.remove(id)} />
        </div>
      </Card>

      {only && <p className="text-sm font-semibold text-ink-muted">{only}</p>}
      <div role="tablist" aria-label="Open or closed" className="flex gap-1 border-b border-line">
        {(["open", "closed"] as const).map((k) => (
          <button key={k} role="tab" type="button" aria-selected={tab === k} onClick={() => { setTab(k); setSelected(new Set()); }}
            className={cx("-mb-px h-11 border-b-2 px-4 text-sm font-medium md:h-9", tab === k ? "border-accent text-ink" : "border-transparent text-ink-muted hover:text-ink")}>
            {k === "open" ? "Open" : "Closed"} <span className="ml-1 rounded bg-surface-sunken px-1.5 text-xs tabular-nums" data-testid={`${k}-count`}>{counts[k]}</span>
          </button>
        ))}
      </div>

      {picked.length > 0 && <BulkBar count={picked.length} focus={focus} run={(x) => void bulk.run(x, picked)} onEditSeveral={() => setEditTarget(buildTicketTarget({ tickets, ids: picked, people, act, current: () => latest.current }))} onClear={() => { setSelected(new Set()); setFocus(null); }} />}
      {bulk.done && <UndoBar done={bulk.done} undo={() => void bulk.undo()} clear={bulk.clear} setDone={bulk.setDone} />}
      {editTarget && <BulkEditDialog open onOpenChange={(o) => { if (!o) setEditTarget(null); }} target={editTarget} onDone={() => setSelected(new Set())} />}
      {error && (
        <div role="alert" className="flex flex-wrap items-center gap-2 rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-ink">
          <span>{error}</span><Button size="sm" onClick={() => window.location.reload()}>Try again</Button>
        </div>
      )}

      {inScope.length === 0 ? (
        <EmptyState title="No tickets yet" body="Make one from a stop, an alarm or a machine page, or start one here."
          action={<span className="flex flex-wrap gap-2"><ButtonLink href={newHref} variant="primary">New ticket</ButtonLink>
            {loadSamples && <Button onClick={() => { void loadSamples(); }}>Load sample tickets</Button>}</span>} />
      ) : shown.length === 0 ? (
        <EmptyState title={filtered ? "Nothing matches these filters" : tab === "open" ? "Nothing open" : "Nothing closed yet"}
          action={filtered ? <Button onClick={() => set(NO_FILTERS)}>Clear filters</Button> : undefined} />
      ) : (
        <TicketList tickets={shown} today={today} selected={selected} onToggle={toggle} columns={columns} extras={extras} cursor={cursor}
          onAll={(on) => setSelected(on ? new Set(ids) : new Set())} />
      )}
    </div>
  );
}

function Due({ t, today }: { t: Ticket; today: string }) {
  if (!t.due_on) return null;
  return isOverdue(t, today)
    ? <span className="font-medium text-danger">Due {t.due_on} · overdue</span>
    : <span className={t.due_on === today ? "font-medium text-ink" : "text-ink-muted"}>Due {t.due_on}{t.due_on === today ? " · today" : ""}</span>;
}

export function commentCount(t: Ticket): number {
  return t.activity.filter((a) => a.type === "comment" && !a.struck_at).length;
}

function TicketList({ tickets, today, selected, onToggle, onAll, columns, extras, cursor }: {
  tickets: Ticket[]; today: string; selected: Set<string>; onToggle: (id: string) => void; onAll: (on: boolean) => void;
  columns: Column[]; extras: Map<string, Extra>; cursor: number;
}) {
  const nowMs = useNowMs();
  const now = new Date(nowMs);
  const has = (c: Column) => columns.includes(c);
  // The page owns order, filters and search (they carry counts, saved views and the keyboard), so the table draws rows only.
  const cols = useMemo<TableColumn<Ticket>[]>(() => {
    const sla = (t: Ticket) => (nowMs && has("sla") ? slaState(t, nowMs, extras.get(t.id)?.sla_due_at) : null);
    const out: TableColumn<Ticket>[] = [
      { id: "ticket", header: "Ticket", pinned: true, sortable: false, phone: 1, className: "min-w-64", value: (t) => `${t.number} ${t.title}`,
        cell: (t) => (<><span className="text-ink-muted">{t.number}</span> {t.title}{t.restricted && <span className="ml-2 rounded border border-line px-1.5 text-xs font-normal text-ink-muted" title="Only the owner, assignees and admins can open it">Restricted</span>}</>) },
      { id: "kind", header: "Kind", sortable: false, value: (t) => KIND_LABEL[t.kind], cell: (t) => <KindBadge k={t.kind} /> },
      { id: "status", header: "Status", sortable: false, phone: 2, value: (t) => STATUS_LABEL[t.status], cell: (t) => <StatusBadge t={t} /> },
      { id: "priority", header: "Priority", sortable: false, value: (t) => (t.priority === "normal" ? "" : PRIORITY_LABEL[t.priority]), cell: (t) => (t.priority !== "normal" ? <PriorityBadge p={t.priority} /> : null) },
    ];
    if (has("link")) out.push({ id: "place", header: "Where", sortable: false, value: (t) => { const p = linkedPlace(t, extras.get(t.id)?.stop); return p ? `${t.line_name ? `${t.line_name} › ` : ""}${p.label}` : ""; },
      cell: (t) => { const p = linkedPlace(t, extras.get(t.id)?.stop); return p ? <span className="text-xs text-ink-muted">{t.line_name ? `${t.line_name} › ` : ""}{p.href ? <Link className="hover:underline" href={p.href}>{p.label}</Link> : p.label}</span> : null; } });
    if (has("sla")) out.push({ id: "due", header: "Due", sortable: false, phone: 3, value: (t) => t.due_on ?? "", cell: (t) => (
      <span className="flex flex-wrap items-center gap-1.5 text-xs"><Due t={t} today={today} />{(() => { const s = sla(t); return s ? <span data-testid="sla" className={cx("rounded border px-1.5", s === "late" ? "border-danger font-medium text-danger" : s === "due_soon" ? "border-accent font-medium text-ink" : "border-line")}>{SLA_LABEL[s]}</span> : null; })()}</span>) });
    out.push({ id: "people", header: "People", sortable: false, value: (t) => [t.owner, ...t.assignees].map((p) => (typeof p === "string" ? p : p?.name ?? "")).filter(Boolean).join(", "), cell: (t) => <PeopleStack owner={t.owner} assignees={t.assignees} /> });
    out.push({ id: "labels", header: "Labels", sortable: false, value: (t) => t.labels.join(", "), cell: (t) => <span className="flex flex-wrap gap-1">{t.labels.map((l) => <span key={l} className="rounded-full border border-line px-2 text-xs">{l}</span>)}</span> });
    out.push({ id: "activity", header: "Comments and files", sortable: false, numeric: true, value: (t) => commentCount(t) + t.attachments.length,
      cell: (t) => <span className="flex items-center justify-end gap-2 text-xs text-ink-muted">{commentCount(t) > 0 && <span aria-label={`${commentCount(t)} comments`} title="Comments">{commentCount(t)} comments</span>}{t.attachments.length > 0 && <span aria-label={`${t.attachments.length} files`} title="Files">{t.attachments.length} files</span>}</span> });
    if (has("updated")) out.push({ id: "updated", header: "Updated", sortable: false, value: (t) => (nowMs ? ageText(t.updated_at, now) : ""), cell: (t) => <span data-testid="updated" className="text-xs text-ink-muted" title={t.updated_at}>{nowMs ? `Updated ${ageText(t.updated_at, now)}` : ""}</span> });
    if (has("age")) out.push({ id: "age", header: "Age", sortable: false, value: (t) => (nowMs ? ageText(t.created_at, now) : ""), cell: (t) => <span data-testid="age" className="text-xs text-ink-muted" title={`Opened ${t.created_at}`}>{nowMs ? ageText(t.created_at, now) : ""}</span> });
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [columns, extras, nowMs, today]);
  const ids = useMemo(() => new Set(tickets.map((t) => t.id)), [tickets]);
  const sel = useMemo(() => ({ ids: selected, onChange: (next: Set<string>) => { if (next.size === 0 || next.size === ids.size) onAll(next.size > 0); else for (const id of ids) if (next.has(id) !== selected.has(id)) onToggle(id); } }), [selected, ids, onAll, onToggle]);
  return (
    <DataTable<Ticket> tableId="tickets" label="Tickets" noun={{ one: "ticket", many: "tickets" }} chrome="table" columns={cols} rows={tickets} rowId={(t) => t.id}
      rowHref={(t) => `/tickets/${encodeURIComponent(t.id)}`} onRowIntent={(t) => warmGet(`/tickets/${encodeURIComponent(t.id)}`)} rowTestId="ticket-row" selectable selection={sel} cursorIndex={cursor} externalKeys
      selectLabel={(t) => `Select ${t.number}`} selectAllLabel="Select all shown" maxHeightClass="max-h-[75vh]" />
  );
}

export { Avatar };
