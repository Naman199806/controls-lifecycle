"use client";
/** The board (brief 201): columns by status, team, owner or machine; drag cards between and within status columns; a WIP
 *  limit per column is shown in words. On a phone the columns scroll sideways with snap. Every card also has a "Move to"
 *  list so it works by keyboard and on a touch screen. */
import { useState } from "react";
import { Badge, Card, Select, cx } from "@/components/ui/primitives";
import { useUndo } from "@/features/undo";
import { groupRows, isOverdueRow, wipText } from "./board-logic";
import { dueText, KindTag, NumberTag, PriorityTag } from "./board-bits";
import type { BoardApi } from "./board-store";
import type { BoardBy, Row } from "./board-types";
import { AddItem } from "./add-item";
import type { Ticket } from "../tickets/types";

const BY: [BoardBy, string][] = [["status", "Status"], ["team", "Team"], ["owner", "Owner"], ["machine", "Machine"]];

function CardView({ r, api, today, by, drag, setDrag, onDropOn, groupKey }: {
  r: Row; api: BoardApi; today: string; by: BoardBy; drag: string | null; setDrag: (id: string | null) => void;
  onDropOn: (colKey: string, beforeId: string | null) => void; groupKey: string;
}) {
  const undoable = useUndo();
  const overdue = isOverdueRow(r, today);
  return (
    <li draggable onDragStart={(e) => { e.dataTransfer.setData("text/plain", r.id); e.dataTransfer.effectAllowed = "move"; setDrag(r.id); }} onDragEnd={() => setDrag(null)}
      onDragOver={(e) => { if (drag) e.preventDefault(); }} onDrop={(e) => { e.preventDefault(); e.stopPropagation(); onDropOn(groupKey, r.id); }}
      aria-label={`${r.number ?? "Draft"} ${r.title}`} data-testid="board-card"
      className={cx("cursor-grab rounded-md border bg-surface p-3 shadow-sm active:cursor-grabbing", drag === r.id ? "opacity-50" : "", overdue ? "border-danger/50" : "border-line")}>
      <div className="flex items-center justify-between gap-2"><NumberTag r={r} /><div className="flex items-center gap-1"><PriorityTag p={r.priority} /><KindTag r={r} /></div></div>
      <p className="mt-1 text-sm font-medium text-ink">{r.title}</p>
      <p className="mt-1 text-xs text-ink-muted">{[r.owner ? `Owner ${r.owner}` : "No owner", r.assignee ? `Assigned ${r.assignee}` : null].filter(Boolean).join(" · ")}</p>
      <p className={cx("text-xs", overdue ? "font-medium text-danger" : "text-ink-muted")}>{dueText(r, today)}</p>
      {(r.comments > 0 || r.attachments > 0 || r.ticket_status) && (
        <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-muted">
          {r.comments > 0 && <span>{r.comments} comment{r.comments === 1 ? "" : "s"}</span>}
          {r.attachments > 0 && <span>{r.attachments} file{r.attachments === 1 ? "" : "s"}</span>}
          {r.ticket_status && <Badge tone="neutral">Ticket: {r.ticket_status}</Badge>}
        </p>
      )}
      {by === "status" && (
        <Select aria-label={`Move ${r.title} to`} value={r.status} className="mt-2 h-9 px-2 text-sm" onChange={(e) => {
          const from = r.status, to = e.target.value;
          api.move(r.id, to);
          if (from !== to) undoable(`Moved ${r.title}.`, async () => { api.move(r.id, from); });
        }}>
          {api.data.board.statuses.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
        </Select>
      )}
    </li>
  );
}

export function BoardView({ rows, api, by, today, tickets, me, onBy }: {
  rows: Row[]; api: BoardApi; by: BoardBy; today: string; tickets: Ticket[]; me: { id: string }; onBy: (b: BoardBy) => void;
}) {
  const [drag, setDrag] = useState<string | null>(null);
  const [msg, setMsg] = useState("");
  const undoable = useUndo();
  const board = api.data.board;
  const cols = groupRows(rows, by, board);
  const byId = new Map(rows.map((r) => [r.id, r]));
  const drop = (colKey: string, beforeId: string | null) => {
    const id = drag; setDrag(null);
    const r = id ? byId.get(id) : null;
    if (!r) return;
    if (by === "status") {
      const from = r.status;
      api.move(r.id, colKey, beforeId); setMsg("");
      if (from !== colKey) undoable(`Moved ${r.title}.`, async () => { api.move(r.id, from); });
      return;
    }
    if (r.ticket_id) { setMsg(`${r.number} is a ticket: its ${by} is set on the ticket, not here.`); return; }
    const none = colKey === "__none";
    api.updateItem(r.id, by === "team" ? { team: none ? "" : colKey } : by === "owner" ? { owner_name: none ? null : colKey } : {});
    setMsg(by === "machine" ? "A machine is set on the item's ticket." : "");
  };
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-2 text-sm text-ink">Columns by
          <Select aria-label="Board columns by" value={by} className="h-9 w-auto px-2 text-sm" onChange={(e) => onBy(e.target.value as BoardBy)}>
            {BY.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></label>
        {msg && <p role="status" className="text-sm text-ink-muted">{msg}</p>}
      </div>
      <div aria-label="Board" className="-mx-4 flex snap-x snap-mandatory gap-3 overflow-x-auto px-4 pb-3 md:mx-0 md:snap-none md:px-0">
        {cols.map((c) => (
          <section key={c.key} aria-label={`Column ${c.label}`} data-testid="board-column"
            onDragOver={(e) => { if (drag) e.preventDefault(); }} onDrop={(e) => { e.preventDefault(); drop(c.key, null); }}
            className={cx("flex w-[85%] shrink-0 snap-start flex-col rounded-lg border bg-surface-sunken p-2 md:w-72", c.over ? "border-danger" : "border-line")}>
            <h3 className="flex items-center justify-between gap-2 px-1 pb-2 text-sm font-semibold text-ink">
              <span>{c.label}</span><span className={cx("text-xs font-normal", c.over ? "font-medium text-danger" : "text-ink-muted")}>{wipText(c)}</span>
            </h3>
            <ul className="min-h-16 flex-1 space-y-2">
              {c.rows.map((r) => <CardView key={r.id} r={r} api={api} today={today} by={by} drag={drag} setDrag={setDrag} onDropOn={drop} groupKey={c.key} />)}
              {c.rows.length === 0 && <li className="rounded-md border border-dashed border-line px-3 py-4 text-center text-xs text-ink-faint">Nothing here. Drop a card.</li>}
            </ul>
          </section>
        ))}
      </div>
      <Card className="px-4 py-3"><AddItem api={api} tickets={tickets} today={today} me={me} /></Card>
    </div>
  );
}
