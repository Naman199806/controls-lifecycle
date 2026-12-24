"use client";
/** The buttons a list's bulk bar gets from brief 261: change several things at once, copy to another line, paste from Excel. */
import { useState } from "react";
import { Button, Select } from "@/components/ui/primitives";
import { usePeople } from "@/features/tickets/store";
import { BulkEditDialog } from "./edit-dialog";
import { CopyLineDialog } from "./copy-line";
import { PasteImportDialog } from "./paste-import";
import { machinesTarget, pmTarget } from "./targets";
import type { PasteTarget } from "./logic";
import { Needs } from "@/features/write-access/needs";

export function PmBulkBar({ lineId, ids, onDone }: { lineId: string; ids: string[]; onDone: () => void }) {
  const people = usePeople();
  const [edit, setEdit] = useState(false);
  const [copy, setCopy] = useState(false);
  return (
    <>
      <Button size="sm" variant="primary" onClick={() => setEdit(true)}>Change interval or owner…</Button>
      <Button size="sm" onClick={() => setCopy(true)}>Copy to another line…</Button>
      {edit && <BulkEditDialog open onOpenChange={setEdit} target={pmTarget(lineId, ids, people)} onDone={onDone} />}
      {copy && <CopyLineDialog open onOpenChange={setCopy} fromLineId={lineId} preselect={ids} onDone={onDone} />}
    </>
  );
}

export function MachineBulkBar({ rows, onDone }: { rows: { id: string; lineId: string }[]; onDone: () => void }) {
  const [edit, setEdit] = useState(false);
  return (
    <>
      <Button size="sm" variant="primary" onClick={() => setEdit(true)}>Change criticality…</Button>
      {edit && <BulkEditDialog open onOpenChange={setEdit} target={machinesTarget(rows)} onDone={onDone} />}
    </>
  );
}

/** A "Paste from Excel" button and its dialog. */
export function PasteButton({ target, scopeId, machines, onDone, label }: { target: PasteTarget; scopeId: string; machines?: string[]; onDone: () => void; label: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)}>{label}</Button>
      {open && <PasteImportDialog open onOpenChange={setOpen} target={target} scopeId={scopeId} machines={machines} onDone={onDone} />}
    </>
  );
}

/** Paste machines from Excel into a line: the line is chosen first, because a pasted machine belongs to one. */
export function PasteMachinesButton({ lines, machines, onDone }: { lines: { id: string; label: string }[]; machines: Record<string, string[]>; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [line, setLine] = useState("");
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Select aria-label="Paste machines into line" value={line} onChange={(e) => setLine(e.target.value)}>
        <option value="">Paste machines into…</option>
        {lines.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
      </Select>
      <Needs action="plant_settings.lines">
        <Button size="sm" disabled={!line} onClick={() => setOpen(true)}>Paste from Excel</Button>
      </Needs>
      {open && line && <PasteImportDialog open onOpenChange={setOpen} target="machines" scopeId={line} machines={machines[line] ?? []} onDone={onDone} />}
    </span>
  );
}
