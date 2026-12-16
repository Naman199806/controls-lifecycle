"use client";
/**
 * Tickets (brief 195): the plant's shared list. Open and Closed tabs with counts, filters with counts, saved filters,
 * sort, bulk change. Every row shows number, title, kind, status, owner and assignees, comments, files and age.
 * Everyone in the plant sees every ticket except Restricted ones. Racklore's own tickets: nothing here writes to a CMMS.
 */
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { Chip } from "@/components/ui/page-parts";
import { Button, ButtonLink, Card, cx, EmptyState, Input, PageHeader, Select } from "@/components/ui/primitives";
import { PageSkeleton } from "@/components/ui/skeleton";
import { usePersona } from "@/features/personas/persona-provider";
import { Avatar, KindBadge, PeopleStack, PriorityBadge, StatusBadge } from "./bits";
import {
  activeFilterCount, ageText, applyFilters, CLOSE_LABEL, facetCounts, isClosed, isOverdue, KIND_LABEL, matches, overdueCount, PRIORITY_LABEL,
  sameFilters, sortTickets, STATUS_LABEL, tabCounts, ticketsToCsv, WAIT_LABEL, type Dim,
} from "./logic";
import { useFilters, useNotices, useNowMs, usePeople, usePlaces, useSavedViews, useSort, useTickets, useToday, useViewer } from "./store";
import {
  CLOSE_REASONS, NO_FILTERS, PRIORITIES, STATUSES, TICKET_KINDS, UNASSIGNED, WAIT_REASONS,
  type CloseReason, type Filters, type SortKey, type Ticket, type TicketKind, type TicketStatus, type WaitReason,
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
  const [filters, setFilters] = useFilters();
  const [sort, setSort] = useSort();
  const { views, save, remove } = useSavedViews();
  const { notices, unread, markRead } = useNotices();
  const [tab, setTab] = useState<"open" | "closed">("open");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [viewName, setViewName] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [message, setMessage] = useState("");
  const search = useRef<HTMLInputElement>(null);
  const today = useToday();
  const me = useMemo(() => ({ id: viewer.id }), [viewer.id]);

  // Keyboard: "/" jumps to search, Escape clears the selection. Typing in a field is never hijacked.
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      const typing = !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
      if (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); search.current?.focus(); }
      if (e.key === "Escape") setSelected(new Set());
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  const inScope = useMemo(() => tickets.filter((t) => (!scopeLine || t.line_id === scopeLine) && (!scopeMachine || t.machine_id === scopeMachine) && (!scopeKind || t.kind === scopeKind)), [tickets, scopeLine, scopeMachine, scopeKind]);
  const afterFilters = useMemo(() => applyFilters(inScope, filters, today, me), [inScope, filters, today, me]);
  const counts = useMemo(() => tabCounts(afterFilters), [afterFilters]);
  const shown = useMemo(() => sortTickets(afterFilters.filter((t) => (tab === "closed") === isClosed(t)), today, sort), [afterFilters, tab, today, sort]);
  const ids = shown.map((t) => t.id);
  const picked = [...selected].filter((id) => ids.includes(id));
  const set = (patch: Partial<Filters>) => {
    setFilters({ ...filters, ...patch }); setSelected(new Set()); setMessage("");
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

  if (!ready || !profile) return <PageSkeleton label="Loading tickets" heading />;

  const count = (dim: Dim) => facetCounts(inScope, filters, dim, today, me);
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
  const filtered = activeFilterCount(filters) > 0;
  const lateAll = overdueCount(inScope, filters, today, me);
  const mineCount = inScope.filter((t) => matches(t, { ...filters, mine: true }, today, me) && !isClosed(t)).length;
  const followCount = inScope.filter((t) => matches(t, { ...filters, following: true }, today, me) && !isClosed(t)).length;
  const sortedEntries = (m: Map<string, string>): [string, string][] => [...m.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  const ownerEntries: [string, string][] = people.map((p) => [p.id, p.name]);

  const toggle = (id: string) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const doAct = (c: Parameters<typeof act>[1]) => {
    const r = act(picked, c);
    setMessage(r.skipped.length ? `${r.skipped.length} left as they were: ${r.skipped[0].message}` : "");
  };
  const newHref = (scope?.machineId ? `/tickets/new?machine=${encodeURIComponent(scope.machineId)}` : "/tickets/new") + (scopeKind ? `${scope?.machineId ? "&" : "?"}kind=${scopeKind}` : "");
  const open = counts.open;

  return (
    <div className="space-y-4">
      <PageHeader title={scope?.title ?? "Tickets"}
        description={`${open} open · ${inScope.filter((t) => isOverdue(t, today)).length} overdue · ${inScope.filter((t) => !t.assignees.length && !isClosed(t)).length} with no assignee`}
        actions={<>
          <Button onClick={() => download(`tickets-${today}.csv`, ticketsToCsv(shown))} disabled={!shown.length}>Download CSV</Button>
          {scopeKind && <ButtonLink href="/tickets">All tickets</ButtonLink>}
          {!scopeKind && <ButtonLink href="/tickets/teams">Teams</ButtonLink>}
          <ButtonLink href={newHref} variant="primary">{scopeKind ? "New work order" : "New ticket"}</ButtonLink>
        </>} />
      <ReadOnlyNote />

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
              <Select aria-label="Sort" className="w-44" value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>
                {SORTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </Select>
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3" role="group" aria-label="Saved filters">
            <span className="text-xs font-medium text-ink">Saved filters</span>
            {views.length === 0 && <span className="text-xs text-ink-muted">None yet. Set filters, name them, save.</span>}
            {views.map((v) => (
              <span key={v.id} className="inline-flex items-center gap-1">
                <Chip on={sameFilters(v.filters, filters)} onClick={() => set(v.filters)}>{v.name}</Chip>
                <button type="button" aria-label={`Delete saved filter ${v.name}`} onClick={() => remove(v.id)}
                  className="h-10 w-8 rounded text-ink-muted hover:bg-surface-sunken hover:text-ink md:h-8">×</button>
              </span>
            ))}
            <form className="ml-auto flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (viewName.trim()) { save(viewName, filters); setViewName(""); } }}>
              <Input aria-label="Name for this filter" placeholder="Name it, e.g. Line 1 overdue" value={viewName} maxLength={60}
                onChange={(e) => setViewName(e.target.value)} className="w-56" />
              <Button type="submit" disabled={!viewName.trim() || !filtered}>Save filter</Button>
            </form>
          </div>
        </div>
      </Card>

      <div role="tablist" aria-label="Open or closed" className="flex gap-1 border-b border-line">
        {(["open", "closed"] as const).map((k) => (
          <button key={k} role="tab" type="button" aria-selected={tab === k} onClick={() => { setTab(k); setSelected(new Set()); }}
            className={cx("-mb-px h-11 border-b-2 px-4 text-sm font-medium md:h-9", tab === k ? "border-accent text-ink" : "border-transparent text-ink-muted hover:text-ink")}>
            {k === "open" ? "Open" : "Closed"} <span className="ml-1 rounded bg-surface-sunken px-1.5 text-xs tabular-nums" data-testid={`${k}-count`}>{counts[k]}</span>
          </button>
        ))}
      </div>

      {picked.length > 0 && (
        <BulkBar count={picked.length} dueDate={dueDate} setDueDate={setDueDate} doAct={doAct} onClear={() => setSelected(new Set())} />
      )}
      {error && (
        <div role="alert" className="flex flex-wrap items-center gap-2 rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-ink">
          <span>{error}</span><Button size="sm" onClick={() => window.location.reload()}>Try again</Button>
        </div>
      )}
      {message && <p role="status" className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink">{message}</p>}

      {inScope.length === 0 ? error ? null : (
        <EmptyState title="No tickets yet" body="A ticket keeps a problem, its owner and its fix together. Make one from a stop, an alarm or a machine page, or start one here."
          action={<span className="flex flex-wrap gap-2"><ButtonLink href={newHref} variant="primary">New ticket</ButtonLink>
            {loadSamples && <Button onClick={() => { void loadSamples(); }}>Load sample tickets</Button>}</span>} />
      ) : shown.length === 0 ? (
        <EmptyState title={filtered ? "Nothing matches these filters" : tab === "open" ? "Nothing open" : "Nothing closed yet"}
          action={filtered ? <Button onClick={() => set(NO_FILTERS)}>Clear filters</Button> : undefined} />
      ) : (
        <TicketList tickets={shown} today={today} selected={selected} onToggle={toggle}
          onAll={(on) => setSelected(on ? new Set(ids) : new Set())} />
      )}
    </div>
  );
}

function BulkBar({ count, dueDate, setDueDate, doAct, onClear }: {
  count: number; dueDate: string; setDueDate: (v: string) => void; doAct: (c: Parameters<ReturnType<typeof useTickets>["act"]>[1]) => void; onClear: () => void;
}) {
  const people = usePeople();
  const [wait, setWait] = useState<WaitReason | "">("");
  const [close, setClose] = useState<CloseReason | "">("");
  return (
    <div role="region" aria-label="Bulk actions" className="sticky top-2 z-10 flex flex-wrap items-end gap-3 rounded-lg border border-accent bg-accent-soft p-3 shadow-sm">
      <p className="mr-2 self-center text-sm font-medium text-ink"><span data-testid="selected-count">{count}</span> selected</p>
      <label className="block"><span className="mb-1 block text-xs font-medium text-ink">Assign to</span>
        <Select aria-label="Assign selected to" value="" onChange={(e) => { const v = e.target.value; if (v) doAct({ kind: "assign", to: v === UNASSIGNED ? null : people.find((p) => p.id === v) ?? null }); }}>
          <option value="">Choose a person…</option>
          {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          <option value={UNASSIGNED}>No assignee</option>
        </Select></label>
      <label className="block"><span className="mb-1 block text-xs font-medium text-ink">Change status</span>
        <Select aria-label="Set status of selected" value="" onChange={(e) => {
          const v = e.target.value as TicketStatus | "";
          if (!v) return;
          doAct({ kind: "status", to: v, wait_reason: v === "waiting" ? wait || null : undefined, close_reason: v === "done" ? close || null : undefined });
        }}>
          <option value="">Choose a status…</option>
          {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
        </Select></label>
      <label className="block"><span className="mb-1 block text-xs font-medium text-ink">If Waiting, for</span>
        <Select aria-label="Waiting for" value={wait} onChange={(e) => setWait(e.target.value as WaitReason | "")}>
          <option value="">Pick one</option>
          {WAIT_REASONS.map((r) => <option key={r} value={r}>{WAIT_LABEL[r]}</option>)}
        </Select></label>
      <label className="block"><span className="mb-1 block text-xs font-medium text-ink">If Done, because</span>
        <Select aria-label="Closed because" value={close} onChange={(e) => setClose(e.target.value as CloseReason | "")}>
          <option value="">Pick one</option>
          {CLOSE_REASONS.filter((r) => r !== "duplicate").map((r) => <option key={r} value={r}>{CLOSE_LABEL[r]}</option>)}
        </Select></label>
      <label className="block"><span className="mb-1 block text-xs font-medium text-ink">Due date</span>
        <span className="flex gap-2"><Input type="date" aria-label="Due date for selected" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
          <Button disabled={!dueDate} onClick={() => { doAct({ kind: "due", to: dueDate }); setDueDate(""); }}>Set</Button></span></label>
      <Button variant="ghost" onClick={onClear}>Clear selection</Button>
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

function TicketList({ tickets, today, selected, onToggle, onAll }: {
  tickets: Ticket[]; today: string; selected: Set<string>; onToggle: (id: string) => void; onAll: (on: boolean) => void;
}) {
  const all = tickets.length > 0 && tickets.every((t) => selected.has(t.id));
  const nowMs = useNowMs();
  const now = new Date(nowMs);
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-surface">
      <div className="flex items-center gap-3 border-b border-line bg-surface-sunken px-3 py-2">
        <input type="checkbox" aria-label="Select all shown" checked={all} onChange={(e) => onAll(e.target.checked)} className="h-5 w-5" />
        <span className="text-xs text-ink-muted" aria-live="polite">{tickets.length} shown</span>
      </div>
      <ul aria-label="Tickets" className="divide-y divide-line">
        {tickets.map((t) => (
          <li key={t.id} data-testid="ticket-row" className={cx("flex items-start gap-3 px-3 py-3", selected.has(t.id) && "bg-accent-soft")}>
            <input type="checkbox" aria-label={`Select ${t.number}`} checked={selected.has(t.id)} onChange={() => onToggle(t.id)} className="mt-1 h-5 w-5 shrink-0" />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <Link href={`/tickets/${encodeURIComponent(t.id)}`} className="font-semibold text-ink hover:text-accent-strong hover:underline">
                  <span className="text-ink-muted">{t.number}</span> {t.title}
                </Link>
                {t.restricted && <span className="rounded border border-line px-1.5 text-xs text-ink-muted" title="Only the owner, assignees and admins can open it">Restricted</span>}
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted">
                <KindBadge k={t.kind} />
                <StatusBadge t={t} />
                {t.priority !== "normal" && <PriorityBadge p={t.priority} />}
                {t.machine_name && <span>{t.line_name ? `${t.line_name} › ` : ""}{t.machine_name}</span>}
                <Due t={t} today={today} />
                {t.labels.map((l) => <span key={l} className="rounded-full border border-line px-2">{l}</span>)}
              </div>
            </div>
            <div className="flex shrink-0 flex-col items-end gap-1.5 text-xs text-ink-muted">
              <PeopleStack owner={t.owner} assignees={t.assignees} />
              <span className="flex items-center gap-2">
                {commentCount(t) > 0 && <span aria-label={`${commentCount(t)} comments`} title="Comments">💬 {commentCount(t)}</span>}
                {t.attachments.length > 0 && <span aria-label={`${t.attachments.length} files`} title="Files">📎 {t.attachments.length}</span>}
                <span title={`Opened ${t.created_at}`}>{nowMs ? ageText(t.created_at, now) : ""}</span>
              </span>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

export { Avatar };
