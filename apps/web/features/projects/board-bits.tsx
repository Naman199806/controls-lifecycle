"use client";
/** Small pieces shared by the board, table and timeline (brief 201). */
import Link from "next/link";
import { useState } from "react";
import { Badge, Input, Select, cx } from "@/components/ui/primitives";
import { PRIORITY_LABEL } from "@/features/tickets/logic";
import { isOverdueRow, kindLabel } from "./board-logic";
import type { BoardConfig, Row } from "./board-types";

const enc = encodeURIComponent;

/** "#1042" links to the ticket; a draft shows "Draft". */
export function NumberTag({ r }: { r: Row }) {
  return r.ticket_id && r.number
    ? <Link href={`/tickets/${enc(r.ticket_id)}`} className="font-mono text-xs text-accent-strong hover:underline">{r.number}</Link>
    : <span className="text-xs text-ink-faint">Draft</span>;
}

export const dueText = (r: Row, today: string): string => (!r.due_on ? "No due date" : isOverdueRow(r, today) ? `Due ${r.due_on} (overdue)` : `Due ${r.due_on}`);

export const PriorityTag = ({ p }: { p: Row["priority"] }) => (p === "normal" ? null : <Badge tone={p === "urgent" ? "danger" : p === "high" ? "accent" : "info"}>{PRIORITY_LABEL[p]}</Badge>);
export const KindTag = ({ r }: { r: Row }) => <Badge>{kindLabel(r.kind)}</Badge>;

/** Text, number or date typed into a cell; saved when the person leaves it or presses Enter. Empty means clear. */
export function Cell({ value, onCommit, label, type = "text", className, disabled, placeholder }: {
  value: string; onCommit: (v: string) => void; label: string; type?: "text" | "number" | "date"; className?: string; disabled?: boolean; placeholder?: string;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const shown = draft ?? value;
  const commit = () => { if (draft !== null && draft !== value) onCommit(draft); setDraft(null); };
  return (
    <Input aria-label={label} type={type} value={shown} disabled={disabled} placeholder={placeholder} inputMode={type === "number" ? "decimal" : undefined}
      className={cx("h-9 min-w-0 px-2 text-sm", className)} onChange={(e) => setDraft(e.target.value)} onBlur={commit}
      onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); if (e.key === "Escape") setDraft(null); }} />
  );
}

export function StatusSelect({ board, row, onChange, label }: { board: Pick<BoardConfig, "statuses">; row: Row; onChange: (key: string) => void; label?: string }) {
  return (
    <Select aria-label={label ?? `Status of ${row.title}`} value={row.status} className="h-9 min-w-0 px-2 text-sm" onChange={(e) => onChange(e.target.value)}>
      {board.statuses.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
    </Select>
  );
}
