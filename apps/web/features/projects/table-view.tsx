"use client";
/** The table (brief 201): rows of items with editable fields inline, group by, sort, and the sum of estimates and cost.
 *  Ticket fields (title, owner, team, priority) are edited on the ticket; drafts are editable here. On a phone each row
 *  becomes a card. */
import { Fragment } from "react";
import { Card, Select, Table, Td, Th } from "@/components/ui/primitives";
import { customText, groupRows, isOverdueRow, parseCustom, sortRows, sums } from "./board-logic";
import { Cell, KindTag, NumberTag, PriorityTag, StatusSelect } from "./board-bits";
import type { BoardApi } from "./board-store";
import type { GroupBy, MilestoneLite, Row, SortKey } from "./board-types";
import { AddItem } from "./add-item";
import { money } from "./logic";
import type { Ticket } from "../tickets/types";

const GROUPS: [GroupBy, string][] = [["", "No grouping"], ["status", "Status"], ["owner", "Owner"], ["assignee", "Assignee"], ["team", "Team"], ["kind", "Kind"], ["priority", "Priority"], ["machine", "Machine"]];
const SORTS: [SortKey, string][] = [["manual", "Board order"], ["due", "Due date"], ["start", "Start date"], ["title", "Title"], ["priority", "Priority"], ["status", "Status"]];
const num = (t: string): number | null | undefined => { const s = t.trim(); if (s === "") return null; const n = Number(s.replace(/[$,\s]/g, "")); return Number.isFinite(n) && n >= 0 ? n : undefined; };

export function TableView({ rows, api, today, groupBy, sort, onGroup, onSort, milestones, tickets, me }: {
  rows: Row[]; api: BoardApi; today: string; groupBy: GroupBy; sort: SortKey; onGroup: (g: GroupBy) => void; onSort: (s: SortKey) => void;
  milestones: MilestoneLite[]; tickets: Ticket[]; me: { id: string };
}) {
  const board = api.data.board;
  const sorted = sortRows(rows, sort, board);
  const groups = groupRows(sorted, groupBy, board).filter((g) => groupBy === "" || g.rows.length > 0);
  const total = sums(rows);
  const fields = board.fields;
  const setNum = (r: Row, key: "estimate_h" | "cost", text: string) => { const v = num(text); if (v !== undefined) api.updateItem(r.id, { [key]: v }); };
  const setCustom = (r: Row, id: string, text: string) => {
    const f = fields.find((x) => x.id === id)!; const v = parseCustom(f, text);
    if (v !== undefined) api.updateItem(r.id, { custom: { ...r.custom, [id]: v } });
  };
  const draft = (r: Row) => !r.ticket_id;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm text-ink">Group by
          <Select aria-label="Group by" value={groupBy} className="h-9 w-auto px-2 text-sm" onChange={(e) => onGroup(e.target.value as GroupBy)}>{GROUPS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></label>
        <label className="flex items-center gap-2 text-sm text-ink">Sort by
          <Select aria-label="Sort by" value={sort} className="h-9 w-auto px-2 text-sm" onChange={(e) => onSort(e.target.value as SortKey)}>{SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></label>
        <p className="text-sm text-ink-muted" data-testid="table-sums">{rows.length} item{rows.length === 1 ? "" : "s"} · {total.estimate_h} h estimated · {money(total.cost)} cost</p>
      </div>

      <div className="hidden overflow-x-auto md:block">
        <Table aria-label="Project items">
          <thead><tr><Th>Item</Th><Th>Status</Th><Th>Owner</Th><Th>Team</Th><Th>Start</Th><Th>Due</Th><Th>Estimate (h)</Th><Th>Cost</Th><Th>Milestone</Th>{fields.map((f) => <Th key={f.id}>{f.name}</Th>)}<Th><span className="sr-only">Remove</span></Th></tr></thead>
          <tbody>
            {groups.map((g) => (
              <Fragment key={g.key || "all"}>
                {groupBy !== "" && <tr><td colSpan={10 + fields.length} className="bg-surface-sunken px-3 py-1.5 text-xs font-semibold text-ink">{g.label} <span className="font-normal text-ink-muted">({g.rows.length}) · {sums(g.rows).estimate_h} h · {money(sums(g.rows).cost)}</span></td></tr>}
                {g.rows.map((r) => (
                  <tr key={r.id} data-testid="table-row">
                    <Td className="min-w-56">
                      <div className="flex items-center gap-2"><NumberTag r={r} /><PriorityTag p={r.priority} /><KindTag r={r} /></div>
                      {draft(r) ? <Cell label={`Title of ${r.title}`} value={r.title} onCommit={(v) => v.trim() && api.updateItem(r.id, { title: v.trim() })} className="mt-1 w-full" />
                        : <p className="mt-1 text-sm text-ink">{r.title}</p>}
                    </Td>
                    <Td><StatusSelect board={board} row={r} onChange={(k) => api.move(r.id, k)} /></Td>
                    <Td>{draft(r) ? <Cell label={`Owner of ${r.title}`} value={r.owner ?? ""} onCommit={(v) => api.updateItem(r.id, { owner_name: v.trim() || null })} className="w-32" /> : <span className="text-sm">{r.owner}</span>}</Td>
                    <Td>{draft(r) ? <Cell label={`Team of ${r.title}`} value={r.team} onCommit={(v) => api.updateItem(r.id, { team: v.trim() })} className="w-28" /> : <span className="text-sm">{r.team || <span className="text-ink-faint">None</span>}</span>}</Td>
                    <Td><Cell type="date" label={`Start of ${r.title}`} value={r.start_on ?? ""} onCommit={(v) => api.updateItem(r.id, { start_on: v || null })} className="w-36" /></Td>
                    <Td><Cell type="date" label={`Due of ${r.title}`} value={r.due_on ?? ""} onCommit={(v) => api.updateItem(r.id, { due_on: v || null })} className={isOverdueRow(r, today) ? "w-36 border-danger" : "w-36"} />
                      {isOverdueRow(r, today) && <span className="text-xs text-danger">overdue</span>}</Td>
                    <Td><Cell type="number" label={`Estimate of ${r.title}`} value={customText(r.estimate_h)} onCommit={(v) => setNum(r, "estimate_h", v)} className="w-20" /></Td>
                    <Td><Cell type="number" label={`Cost of ${r.title}`} value={customText(r.cost)} onCommit={(v) => setNum(r, "cost", v)} className="w-24" /></Td>
                    <Td><Select aria-label={`Milestone of ${r.title}`} value={r.milestone_id ?? ""} className="h-9 min-w-0 px-2 text-sm" onChange={(e) => api.updateItem(r.id, { milestone_id: e.target.value || null })}>
                      <option value="">None</option>{milestones.map((m) => <option key={m.id} value={m.id}>{m.title}</option>)}</Select></Td>
                    {fields.map((f) => (
                      <Td key={f.id}>{f.type === "select"
                        ? <Select aria-label={`${f.name} of ${r.title}`} value={customText(r.custom[f.id])} className="h-9 min-w-0 px-2 text-sm" onChange={(e) => setCustom(r, f.id, e.target.value)}><option value="">None</option>{f.options.map((o) => <option key={o}>{o}</option>)}</Select>
                        : <Cell type={f.type === "date" ? "date" : f.type === "text" ? "text" : "number"} label={`${f.name} of ${r.title}`} value={customText(r.custom[f.id])} onCommit={(v) => setCustom(r, f.id, v)} className="w-28" />}</Td>
                    ))}
                    <Td><button type="button" className="h-9 rounded-md px-2 text-xs text-ink-muted hover:text-danger" aria-label={`Remove ${r.title} from the project`} onClick={() => api.remove(r.id)}>Remove</button></Td>
                  </tr>
                ))}
              </Fragment>
            ))}
            {rows.length === 0 && <tr><td colSpan={10 + fields.length} className="px-3 py-6 text-center text-sm text-ink-muted">No items match. Add one below.</td></tr>}
          </tbody>
          <tfoot><tr><Td className="font-semibold">Total</Td><Td /><Td /><Td /><Td /><Td /><Td className="font-semibold tabular-nums">{total.estimate_h}</Td><Td className="font-semibold tabular-nums">{money(total.cost)}</Td><Td colSpan={2 + fields.length} /></tr></tfoot>
        </Table>
      </div>

      <ul aria-label="Project items" className="space-y-2 md:hidden">
        {groups.flatMap((g) => g.rows).map((r) => (
          <li key={r.id}><Card className="space-y-1 px-3 py-3">
            <div className="flex items-center gap-2"><NumberTag r={r} /><PriorityTag p={r.priority} /><KindTag r={r} /></div>
            <p className="text-sm font-medium text-ink">{r.title}</p>
            <p className="text-xs text-ink-muted">{[r.owner ?? "No owner", r.team || null, r.machine_name].filter(Boolean).join(" · ")}</p>
            <p className={isOverdueRow(r, today) ? "text-xs text-danger" : "text-xs text-ink-muted"}>{r.start_on ? `${r.start_on} to ` : ""}{r.due_on ?? "No due date"}{isOverdueRow(r, today) ? " (overdue)" : ""}</p>
            <p className="text-xs text-ink-muted">{r.estimate_h ?? 0} h · {money(r.cost ?? 0)}</p>
            <StatusSelect board={board} row={r} label={`Status of ${r.title} (card)`} onChange={(k) => api.move(r.id, k)} />
          </Card></li>
        ))}
      </ul>
      <Card className="px-4 py-3"><AddItem api={api} tickets={tickets} today={today} me={me} /></Card>
    </div>
  );
}
