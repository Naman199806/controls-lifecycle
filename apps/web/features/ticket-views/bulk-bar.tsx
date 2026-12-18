"use client";
/** What can be done to the selected tickets, and the one undo for the last batch. */
import { useEffect, useRef, useState } from "react";
import { Button, Input, Select } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { listPlantProjects } from "@/features/projects/api";
import { useBoard } from "@/features/projects/board-store";
import type { BulkAction } from "../tickets/bulk";
import { CLOSE_LABEL, PRIORITY_LABEL, STATUS_LABEL, WAIT_LABEL } from "../tickets/logic";
import { usePlantId } from "../tickets/pickers/data";
import { usePeople } from "../tickets/store";
import { CLOSE_REASONS, PRIORITIES, STATUSES, UNASSIGNED, WAIT_REASONS, type CloseReason, type Priority, type TicketStatus, type WaitReason } from "../tickets/types";
import type { Done } from "./use-bulk";

export interface FocusWanted { field: "assign" | "label" | "close"; n: number }
const FOCUS = { assign: "Assign selected to", label: "Add label to selected", close: "Close selected as" };
const L = "mb-1 block text-xs font-medium text-ink";

export function BulkBar({ count, run, onClear, focus, onEditSeveral }: { count: number; run: (a: BulkAction) => void; onClear: () => void; focus: FocusWanted | null; onEditSeveral?: () => void }) {
  const people = usePeople();
  const plantId = usePlantId();
  const projects = useLoad(async () => (plantId ? (await listPlantProjects(plantId)).items : []), [plantId]);
  const [wait, setWait] = useState<WaitReason | "">("");
  const [close, setClose] = useState<CloseReason | "">("");
  const [label, setLabel] = useState("");
  const [due, setDue] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (focus) box.current?.querySelector<HTMLElement>(`[aria-label="${FOCUS[focus.field]}"]`)?.focus();
  }, [focus]);
  const reasons = CLOSE_REASONS.filter((r) => r !== "duplicate"); // each duplicate names its own original
  return (
    <div ref={box} role="region" aria-label="Bulk actions" className="sticky top-2 z-10 flex flex-wrap items-end gap-3 rounded-lg border border-accent bg-accent-soft p-3 shadow-sm">
      <p className="mr-2 self-center text-sm font-medium text-ink"><span data-testid="selected-count">{count}</span> selected</p>
      <label className="block"><span className={L}>Assign to</span>
        <Select aria-label="Assign selected to" value="" onChange={(e) => { const v = e.target.value; if (v) run({ action: "assign", assignee: v === UNASSIGNED ? null : people.find((p) => p.id === v) ?? null }); }}>
          <option value="">Choose a person…</option>
          {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          <option value={UNASSIGNED}>No assignee</option>
        </Select></label>
      <form onSubmit={(e) => { e.preventDefault(); if (label.trim()) { run({ action: "label", label }); setLabel(""); } }}>
        <span className={L}>Label</span>
        <span className="flex gap-2"><Input aria-label="Add label to selected" value={label} maxLength={30} onChange={(e) => setLabel(e.target.value)} className="w-32" />
          <Button type="submit" disabled={!label.trim()}>Add label</Button></span>
      </form>
      <label className="block"><span className={L}>Due date</span>
        <span className="flex gap-2"><Input type="date" aria-label="Due date for selected" value={due} onChange={(e) => setDue(e.target.value)} />
          <Button disabled={!due} onClick={() => { run({ action: "due", due_on: due }); setDue(""); }}>Set</Button></span></label>
      <label className="block"><span className={L}>Priority</span>
        <Select aria-label="Set priority of selected" value="" onChange={(e) => { const v = e.target.value as Priority | ""; if (v) run({ action: "priority", priority: v }); }}>
          <option value="">Choose a priority…</option>
          {PRIORITIES.map((p) => <option key={p} value={p}>{PRIORITY_LABEL[p]}</option>)}
        </Select></label>
      <label className="block"><span className={L}>Move to project</span>
        <Select aria-label="Move selected to project" value="" onChange={(e) => {
          const p = projects.data?.find((x) => x.id === e.target.value);
          if (p) run({ action: "project", project_id: p.id, title: p.title });
        }}>
          <option value="">Choose a project…</option>
          {(projects.data ?? []).filter((p) => p.status !== "done" && p.status !== "dropped").map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
        </Select></label>
      <label className="block"><span className={L}>Close with a reason</span>
        <Select aria-label="Close selected as" value="" onChange={(e) => { const v = e.target.value as CloseReason | ""; if (v) run({ action: "status", status: "done", close_reason: v }); }}>
          <option value="">Choose a reason…</option>
          {reasons.map((r) => <option key={r} value={r}>{CLOSE_LABEL[r]}</option>)}
        </Select></label>
      <label className="block"><span className={L}>Change status</span>
        <Select aria-label="Set status of selected" value="" onChange={(e) => {
          const v = e.target.value as TicketStatus | "";
          if (v) run({ action: "status", status: v, wait_reason: v === "waiting" ? wait || null : undefined, close_reason: v === "done" ? close || null : undefined });
        }}>
          <option value="">Choose a status…</option>
          {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
        </Select></label>
      <label className="block"><span className={L}>If Waiting, for</span>
        <Select aria-label="Waiting for" value={wait} onChange={(e) => setWait(e.target.value as WaitReason | "")}>
          <option value="">Pick one</option>
          {WAIT_REASONS.map((r) => <option key={r} value={r}>{WAIT_LABEL[r]}</option>)}
        </Select></label>
      <label className="block"><span className={L}>If Done, because</span>
        <Select aria-label="Closed because" value={close} onChange={(e) => setClose(e.target.value as CloseReason | "")}>
          <option value="">Pick one</option>
          {reasons.map((r) => <option key={r} value={r}>{CLOSE_LABEL[r]}</option>)}
        </Select></label>
      {onEditSeveral && <Button variant="primary" onClick={onEditSeveral}>Change several things…</Button>}
      <Button variant="ghost" onClick={onClear}>Clear selection</Button>
    </div>
  );
}

/** The demo takes a project move back on that project's board. */
function ProjectUndo({ project, onDone }: { project: NonNullable<Done["project"]>; onDone: () => void }) {
  const board = useBoard(project.project_id);
  return <Button size="sm" onClick={() => {
    for (const i of board.data.items) if (i.ticket_id && project.ticket_ids.includes(i.ticket_id)) board.remove(i.id);
    onDone();
  }}>Undo</Button>;
}

export function UndoBar({ done, undo, clear, setDone }: { done: Done; undo: () => void; clear: () => void; setDone: (d: Done) => void }) {
  return (
    <div role="status" data-testid="bulk-result" className="flex flex-wrap items-center gap-3 rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink">
      <span>{done.text}</span>
      {done.undo && <Button size="sm" onClick={undo}>Undo</Button>}
      {done.project && <ProjectUndo project={done.project} onDone={() => setDone({ text: "Taken back out of the project.", undo: null })} />}
      <Button size="sm" variant="ghost" className="ml-auto" onClick={clear}>Dismiss</Button>
    </div>
  );
}
