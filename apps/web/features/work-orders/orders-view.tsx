"use client";
/**
 * Work orders (brief 179): what is open, overdue and unassigned at a glance, and act on it in bulk. One list of
 * Racklore's own orders, shown as a List (planners) or a Board (columns by status). Filters stay, can be saved as
 * named views, and every change records who and when. Read-only toward the plant's CMMS: the CSV export is the hand-off.
 */
import Link from "next/link";
import { useMemo, useState } from "react";
import { Chip } from "@/components/ui/page-parts";
import { Badge, Button, ButtonLink, Card, cx, EmptyState, Input, PageHeader, Select, Table, Td, Th } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { usePersona } from "@/features/personas/persona-provider";
import {
  activeFilterCount, byStatus, facetCounts, applyFilters, isOverdue, ordersToCsv, overdueCount, PRIORITY_LABEL,
  sameFilters, sortOrders, STATUS_LABEL, whenText, type Dim,
} from "./orders-logic";
import { useFilters, useOrders, usePeople, usePlaces, useSavedViews, useToday, useViewMode } from "./orders-store";
import { NO_FILTERS, PRIORITIES, STATUSES, UNASSIGNED, type Filters, type Order, type OrderStatus, type Priority } from "./orders-types";

export const STATUS_TONE: Record<OrderStatus, "neutral" | "accent" | "info" | "success"> = {
  open: "neutral", assigned: "info", in_progress: "accent", waiting_parts: "neutral", done: "success",
};
export const PRIORITY_TONE: Record<Priority, "neutral" | "danger" | "accent" | "info"> = { urgent: "danger", high: "accent", normal: "neutral", low: "info" };

export function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function ReadOnlyNote() {
  return (
    <p className="rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink-muted">
      Orders made here are Racklore&apos;s own. We never write to your CMMS: download the CSV and import it there, or{" "}
      <Link href="/work-orders/import" className="text-accent-strong underline-offset-2 hover:underline">import your CMMS history</Link> into Racklore.
    </p>
  );
}

export function OrdersView() {
  const { ready, orders, act } = useOrders();
  const { profile } = usePersona();
  const people = usePeople();
  const places = usePlaces();
  const [mode, setMode] = useViewMode();
  const [filters, setFilters] = useFilters();
  const { views, save, remove } = useSavedViews();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [viewName, setViewName] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [note, setNote] = useState("");
  const today = useToday();

  const shown = useMemo(() => sortOrders(applyFilters(orders, filters, today), today), [orders, filters, today]);
  const ids = shown.map((o) => o.id);
  const picked = [...selected].filter((id) => ids.includes(id));
  const set = (patch: Partial<Filters>) => { setFilters({ ...filters, ...patch }); setSelected(new Set()); };

  const options = useMemo(() => {
    const line = new Map<string, string>(), machine = new Map<string, string>();
    for (const p of places.data ?? []) { line.set(p.line_id, p.line); machine.set(p.machine_id, p.machine); }
    for (const o of orders) {
      if (o.line_id) line.set(o.line_id, o.line_name ?? o.line_id);
      if (o.machine_id) machine.set(o.machine_id, o.machine_name ?? o.machine_id);
    }
    return { line, machine };
  }, [orders, places.data]);

  if (!ready || !profile) return <Loading label="Loading work orders…" />;

  const count = (dim: Dim) => facetCounts(orders, filters, dim, today);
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
  const lateAll = overdueCount(orders, filters, today);
  const unassigned = orders.filter((o) => !o.assignee && o.status !== "done").length;
  const open = orders.filter((o) => o.status !== "done").length;
  const sortedEntries = (m: Map<string, string>): [string, string][] => [...m.entries()].sort((a, b) => a[1].localeCompare(b[1]));

  const toggle = (id: string) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const doAct = (c: Parameters<typeof act>[1]) => { act(picked, c); };

  return (
    <div className="space-y-4">
      <PageHeader title="Work orders"
        description={`${open} open · ${orders.filter((o) => isOverdue(o, today)).length} overdue · ${unassigned} unassigned`}
        actions={<>
          <div role="group" aria-label="View" className="inline-flex rounded-md border border-line-strong bg-surface p-0.5">
            {(["list", "board"] as const).map((m) => (
              <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}
                className={cx("h-10 rounded px-3 text-sm font-medium md:h-8", mode === m ? "bg-accent text-accent-ink" : "text-ink-muted hover:text-ink")}>
                {m === "list" ? "List" : "Board"}
              </button>
            ))}
          </div>
          <Button onClick={() => download(`work-orders-${today}.csv`, ordersToCsv(shown))} disabled={!shown.length}>Download CSV</Button>
          <ButtonLink href="/work-orders/new" variant="primary">New work order</ButtonLink>
        </>} />
      <ReadOnlyNote />

      <Card>
        <div className="space-y-3 p-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            {sel("line", "Line", "All lines", sortedEntries(options.line))}
            {sel("machine", "Machine", "All machines", sortedEntries(options.machine))}
            {sel("status", "Status", "Any status", STATUSES.map((s) => [s, STATUS_LABEL[s]] as [string, string]))}
            {sel("assignee", "Assignee", "Anyone", people.map((p) => [p.id, p.name] as [string, string]), [[UNASSIGNED, "Unassigned"]])}
            {sel("priority", "Priority", "Any priority", PRIORITIES.map((p) => [p, PRIORITY_LABEL[p]] as [string, string]))}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Chip on={filters.overdue} onClick={() => set({ overdue: !filters.overdue })} count={lateAll}>Overdue</Chip>
            {filtered && <Button size="sm" variant="ghost" onClick={() => set(NO_FILTERS)}>Clear filters</Button>}
            <span className="ml-auto text-xs text-ink-muted" aria-live="polite">{shown.length} of {orders.length} shown</span>
          </div>
          <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3" role="group" aria-label="Saved views">
            <span className="text-xs font-medium text-ink">Saved views</span>
            {views.length === 0 && <span className="text-xs text-ink-muted">None yet. Set filters, name them, save.</span>}
            {views.map((v) => (
              <span key={v.id} className="inline-flex items-center gap-1">
                <Chip on={sameFilters(v.filters, filters)} onClick={() => set(v.filters)}>{v.name}</Chip>
                <button type="button" aria-label={`Delete saved view ${v.name}`} onClick={() => remove(v.id)}
                  className="h-8 w-8 rounded text-ink-muted hover:bg-surface-sunken hover:text-ink">×</button>
              </span>
            ))}
            <form className="ml-auto flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (viewName.trim()) { save(viewName, filters); setViewName(""); } }}>
              <Input aria-label="Name for this view" placeholder="Name this view, e.g. Line 1 overdue" value={viewName} maxLength={60}
                onChange={(e) => setViewName(e.target.value)} className="w-64" />
              <Button type="submit" disabled={!viewName.trim() || !filtered}>Save view</Button>
            </form>
          </div>
        </div>
      </Card>

      {picked.length > 0 && (
        <div role="region" aria-label="Bulk actions" className="sticky top-2 z-10 flex flex-wrap items-end gap-3 rounded-lg border border-accent bg-accent-soft p-3 shadow-sm">
          <p className="mr-2 self-center text-sm font-medium text-ink"><span data-testid="selected-count">{picked.length}</span> selected</p>
          <label className="block"><span className="mb-1 block text-xs font-medium text-ink">Assign to</span>
            <Select aria-label="Assign selected to" value="" onChange={(e) => { const v = e.target.value; if (v) doAct({ kind: "assign", to: v === UNASSIGNED ? null : people.find((p) => p.id === v) ?? null }); }}>
              <option value="">Choose a person…</option>
              {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              <option value={UNASSIGNED}>Unassigned</option>
            </Select></label>
          <label className="block"><span className="mb-1 block text-xs font-medium text-ink">Change status</span>
            <Select aria-label="Set status of selected" value="" onChange={(e) => { if (e.target.value) doAct({ kind: "status", to: e.target.value as OrderStatus }); }}>
              <option value="">Choose a status…</option>
              {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
            </Select></label>
          <label className="block"><span className="mb-1 block text-xs font-medium text-ink">Due date</span>
            <span className="flex gap-2"><Input type="date" aria-label="Due date for selected" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
              <Button disabled={!dueDate} onClick={() => { doAct({ kind: "due", to: dueDate }); setDueDate(""); }}>Set</Button></span></label>
          <label className="block"><span className="mb-1 block text-xs font-medium text-ink">Note</span>
            <span className="flex gap-2"><Input aria-label="Note for selected" value={note} placeholder="Add a note to each" maxLength={500} onChange={(e) => setNote(e.target.value)} />
              <Button disabled={!note.trim()} onClick={() => { doAct({ kind: "note", text: note }); setNote(""); }}>Add note</Button></span></label>
          <Button variant="ghost" onClick={() => setSelected(new Set())}>Clear selection</Button>
        </div>
      )}

      {orders.length === 0 ? (
        <EmptyState title="No work orders yet" body="Make one from a stop, a fault or a machine page, or start one here."
          action={<ButtonLink href="/work-orders/new" variant="primary">New work order</ButtonLink>} />
      ) : shown.length === 0 ? (
        <EmptyState title="Nothing matches these filters" action={<Button onClick={() => set(NO_FILTERS)}>Clear filters</Button>} />
      ) : mode === "list" ? (
        <ListTable orders={shown} today={today} selected={selected} onToggle={toggle}
          onAll={(on) => setSelected(on ? new Set(ids) : new Set())} />
      ) : (
        <Board orders={shown} today={today} onMove={(id, s) => act([id], { kind: "status", to: s })} />
      )}
    </div>
  );
}

function Due({ o, today }: { o: Order; today: string }) {
  if (!o.due_on) return <span className="text-ink-muted">No date</span>;
  return isOverdue(o, today)
    ? <span className="font-medium text-danger">{o.due_on} · overdue</span>
    : <span className={o.due_on === today ? "font-medium text-ink" : "text-ink"}>{o.due_on}{o.due_on === today ? " · today" : ""}</span>;
}

export function lastChange(o: Order): string {
  const a = o.activity[o.activity.length - 1];
  return a ? `${a.text} · ${a.by.name} · ${whenText(a.at)}` : `Updated ${whenText(o.updated_at)}`;
}

function ListTable({ orders, today, selected, onToggle, onAll }: {
  orders: Order[]; today: string; selected: Set<string>; onToggle: (id: string) => void; onAll: (on: boolean) => void;
}) {
  const all = orders.length > 0 && orders.every((o) => selected.has(o.id));
  return (
    <div className="overflow-x-auto rounded-lg border border-line bg-surface">
      <Table aria-label="Work orders">
        <thead>
          <tr>
            <Th className="w-10"><input type="checkbox" aria-label="Select all shown" checked={all} onChange={(e) => onAll(e.target.checked)} className="h-5 w-5" /></Th>
            <Th>Order</Th><Th>Machine</Th><Th>Status</Th><Th>Priority</Th><Th>Assignee</Th><Th>Due</Th><Th>Last change</Th>
          </tr>
        </thead>
        <tbody>
          {orders.map((o) => (
            <tr key={o.id} data-testid="order-row" className={cx(selected.has(o.id) && "bg-accent-soft")}>
              <Td><input type="checkbox" aria-label={`Select ${o.number}`} checked={selected.has(o.id)} onChange={() => onToggle(o.id)} className="h-5 w-5" /></Td>
              <Td>
                <Link href={`/work-orders/${encodeURIComponent(o.id)}`} className="font-medium text-accent-strong hover:underline">{o.number}</Link>
                <div className="max-w-xs text-sm text-ink">{o.title}</div>
                {o.source.kind !== "manual" && <div className="text-xs text-ink-muted">From {o.source.label}</div>}
              </Td>
              <Td><div>{o.machine_name ?? "—"}</div><div className="text-xs text-ink-muted">{o.line_name}</div></Td>
              <Td><Badge tone={STATUS_TONE[o.status]}>{STATUS_LABEL[o.status]}</Badge></Td>
              <Td><Badge tone={PRIORITY_TONE[o.priority]}>{PRIORITY_LABEL[o.priority]}</Badge></Td>
              <Td>{o.assignee?.name ?? <span className="text-ink-muted">Unassigned</span>}</Td>
              <Td><Due o={o} today={today} /></Td>
              <Td><span className="text-xs text-ink-muted">{lastChange(o)}</span></Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function Board({ orders, today, onMove }: { orders: Order[]; today: string; onMove: (id: string, s: OrderStatus) => void }) {
  const cols = byStatus(orders, today);
  return (
    <div className="grid gap-3 overflow-x-auto pb-2 md:grid-cols-5" data-testid="board">
      {STATUSES.map((s) => (
        <section key={s} aria-label={STATUS_LABEL[s]} className="min-w-56 rounded-lg border border-line bg-surface-sunken p-2">
          <h2 className="mb-2 flex items-center justify-between px-1 text-sm font-semibold text-ink">{STATUS_LABEL[s]}<Badge>{cols[s].length}</Badge></h2>
          <ul className="space-y-2">
            {cols[s].map((o) => (
              <li key={o.id} data-testid="board-card" className="rounded-md border border-line bg-surface p-2.5 text-sm">
                <Link href={`/work-orders/${encodeURIComponent(o.id)}`} className="font-medium text-accent-strong hover:underline">{o.number}</Link>
                <p className="mt-0.5 text-ink">{o.title}</p>
                <p className="text-xs text-ink-muted">{o.machine_name} · {o.assignee?.name ?? "Unassigned"}</p>
                <p className="mt-1 flex flex-wrap items-center gap-1.5"><Badge tone={PRIORITY_TONE[o.priority]}>{PRIORITY_LABEL[o.priority]}</Badge><span className="text-xs"><Due o={o} today={today} /></span></p>
                <Select aria-label={`Move ${o.number} to`} value={o.status} className="mt-2" onChange={(e) => onMove(o.id, e.target.value as OrderStatus)}>
                  {STATUSES.map((x) => <option key={x} value={x}>{STATUS_LABEL[x]}</option>)}
                </Select>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

