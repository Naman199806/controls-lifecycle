"use client";
/** "+ Add item" at the bottom of any view (brief 201): type a title for a draft, or # to pick an existing ticket; bulk add
 *  tickets from a filter. A ticket keeps living in the ticket list: the project holds a reference and its own status. */
import { useState } from "react";
import { Badge, Button, Input, Select } from "@/components/ui/primitives";
import { applyFilters, STATUS_LABEL } from "@/features/tickets/logic";
import { NO_FILTERS as NO_TICKET_FILTERS, STATUSES, type Filters, type Ticket } from "@/features/tickets/types";
import { parseAdd } from "./board-logic";
import type { BoardApi } from "./board-store";

const pickable = (t: Ticket) => ({ id: t.id, title: t.title, owner: t.owner.name, team: t.team, kind: t.kind, priority: t.priority, line_id: t.line_id, machine_id: t.machine_id, due_on: null as string | null });

export function AddItem({ api, tickets, today, me, status }: { api: BoardApi; tickets: Ticket[]; today: string; me: { id: string }; status?: string }) {
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [filters, setFilters] = useState<Filters>(NO_TICKET_FILTERS);
  const inProject = new Set(api.data.items.map((i) => i.ticket_id).filter(Boolean));
  const parsed = parseAdd(text);
  const q = parsed.kind === "ticket" ? parsed.query.toLowerCase() : "";
  const found = parsed.kind === "ticket"
    ? tickets.filter((t) => !inProject.has(t.id) && (!q || `${t.number} ${t.title}`.toLowerCase().includes(q))).slice(0, 6)
    : [];
  const bulk = applyFilters(tickets, filters, today, me).filter((t) => !inProject.has(t.id));
  const addDraft = () => { if (parsed.kind === "draft") { api.addItem({ title: parsed.title, status }); setText(""); setNote(`Added "${parsed.title}".`); } };
  const addOne = (t: Ticket) => { api.addTickets([pickable(t)], status); setText(""); setNote(`Added ${t.number} ${t.title}.`); };
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Input aria-label="Add item" value={text} placeholder="+ Add item: type a title, or # to pick a ticket" className="h-10 min-w-0 flex-1 text-sm md:max-w-md"
          onChange={(e) => { setText(e.target.value); setNote(""); }} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (parsed.kind === "draft") addDraft(); else if (found[0]) addOne(found[0]); } }} />
        <Button disabled={parsed.kind !== "draft"} onClick={addDraft}>Add item</Button>
        {note && <span role="status" className="text-sm text-ink-muted">{note}</span>}
      </div>
      {parsed.kind === "ticket" && (
        <ul aria-label="Matching tickets" className="max-w-xl divide-y divide-line rounded-md border border-line bg-surface">
          {found.length === 0 && <li className="px-3 py-2 text-sm text-ink-muted">No ticket matches. Tickets already on this project are not listed.</li>}
          {found.map((t) => (
            <li key={t.id}><button type="button" className="flex min-h-10 w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-surface-sunken" onClick={() => addOne(t)}>
              <span className="font-mono text-xs text-accent-strong">{t.number}</span><span className="min-w-0 flex-1 truncate">{t.title}</span><Badge>{STATUS_LABEL[t.status]}</Badge>
            </button></li>
          ))}
        </ul>
      )}
      <details className="text-sm">
        <summary className="cursor-pointer text-ink-muted hover:text-ink">Add tickets from a filter</summary>
        <div className="mt-2 flex flex-wrap items-end gap-2">
          <Select aria-label="Ticket status to add" value={filters.status} className="h-9 w-auto px-2 text-sm" onChange={(e) => setFilters({ ...filters, status: e.target.value })}>
            <option value="">Any status</option>{STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}</Select>
          <Input aria-label="Ticket team to add" placeholder="Team" value={filters.team} className="h-9 w-32 px-2 text-sm" onChange={(e) => setFilters({ ...filters, team: e.target.value })} />
          <Input aria-label="Ticket search to add" placeholder="Search tickets" value={filters.q} className="h-9 w-40 px-2 text-sm" onChange={(e) => setFilters({ ...filters, q: e.target.value })} />
          <label className="flex min-h-9 items-center gap-1.5"><input type="checkbox" className="h-4 w-4 accent-[var(--color-accent)]" checked={filters.mine} onChange={(e) => setFilters({ ...filters, mine: e.target.checked })} />Mine</label>
          <Button disabled={bulk.length === 0} onClick={() => { const n = api.addTickets(bulk.map(pickable), status); setNote(`Added ${n} ticket${n === 1 ? "" : "s"}.`); }}>
            Add {bulk.length} ticket{bulk.length === 1 ? "" : "s"}</Button>
        </div>
      </details>
    </div>
  );
}
