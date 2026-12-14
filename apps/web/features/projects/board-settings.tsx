"use client";
/** Board settings (brief 201): the project's statuses with optional WIP limits, its custom fields and its shutdown windows.
 *  Everything a template made is editable here. A status that still holds items cannot be removed. */
import { useState } from "react";
import { Button, Field, Input, Select } from "@/components/ui/primitives";
import { boardProblem, statusKey } from "./board-logic";
import type { BoardApi } from "./board-store";
import { FIELD_TYPES, type BoardConfig, type FieldType } from "./board-types";

const TYPE_LABEL: Record<FieldType, string> = { text: "Text", number: "Number", select: "Single select", date: "Date", cost: "Cost" };

export function BoardSettings({ api }: { api: BoardApi }) {
  const cfg = api.data.board;
  const [err, setErr] = useState("");
  const [newStatus, setNewStatus] = useState("");
  const [fName, setFName] = useState("");
  const [fType, setFType] = useState<FieldType>("text");
  const [fOpts, setFOpts] = useState("");
  const [wStart, setWStart] = useState("");
  const [wEnd, setWEnd] = useState("");
  const [wLabel, setWLabel] = useState("Shutdown window");
  const used = (key: string) => api.data.items.some((i) => i.status === key);
  const save = (next: BoardConfig) => { const p = boardProblem(next); if (p) { setErr(p); return; } setErr(api.setConfig(next) ?? ""); };
  const setStatus = (i: number, patch: Partial<BoardConfig["statuses"][number]>) => save({ ...cfg, statuses: cfg.statuses.map((s, n) => (n === i ? { ...s, ...patch } : s)) });
  const swap = (i: number, d: number) => { const s = [...cfg.statuses]; [s[i], s[i + d]] = [s[i + d], s[i]]; save({ ...cfg, statuses: s }); };
  return (
    <details className="rounded-md border border-line bg-surface px-4 py-3">
      <summary className="cursor-pointer text-sm font-medium text-ink">Board settings: statuses, WIP limits, fields, windows</summary>
      <div className="mt-3 space-y-5">
        {err && <p role="alert" className="text-sm text-danger">{err}</p>}
        <section aria-label="Statuses" className="space-y-2">
          <h3 className="text-sm font-semibold text-ink">Statuses (columns, left to right)</h3>
          <ul className="space-y-2">
            {cfg.statuses.map((s, i) => (
              <li key={s.key} className="flex flex-wrap items-center gap-2">
                <Input aria-label={`Name of status ${s.label}`} defaultValue={s.label} className="h-9 w-40 px-2 text-sm" onBlur={(e) => e.target.value.trim() && e.target.value !== s.label && setStatus(i, { label: e.target.value.trim() })} />
                <Input aria-label={`WIP limit of ${s.label}`} type="number" min={1} placeholder="No limit" defaultValue={s.wip ?? ""} className="h-9 w-24 px-2 text-sm"
                  onBlur={(e) => { const v = e.target.value.trim() === "" ? null : Number(e.target.value); if (v !== s.wip) setStatus(i, { wip: v }); }} />
                <label className="flex items-center gap-1.5 text-sm"><input type="checkbox" className="h-4 w-4 accent-[var(--color-accent)]" checked={s.done} onChange={(e) => setStatus(i, { done: e.target.checked })} />Counts as done</label>
                <Button size="sm" disabled={i === 0} aria-label={`Move ${s.label} left`} onClick={() => swap(i, -1)}>Left</Button>
                <Button size="sm" disabled={i === cfg.statuses.length - 1} aria-label={`Move ${s.label} right`} onClick={() => swap(i, 1)}>Right</Button>
                <Button size="sm" disabled={used(s.key) || cfg.statuses.length < 2} aria-label={`Remove status ${s.label}`} title={used(s.key) ? "Move its items first" : undefined}
                  onClick={() => save({ ...cfg, statuses: cfg.statuses.filter((_, n) => n !== i) })}>Remove</Button>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-end gap-2">
            <Field label="New status"><Input aria-label="New status name" value={newStatus} className="h-9 px-2 text-sm" onChange={(e) => setNewStatus(e.target.value)} placeholder="Blocked" /></Field>
            <Button disabled={!newStatus.trim()} onClick={() => { save({ ...cfg, statuses: [...cfg.statuses.slice(0, -1), { key: statusKey(newStatus, cfg.statuses.map((s) => s.key)), label: newStatus.trim(), wip: null, done: false }, cfg.statuses[cfg.statuses.length - 1]] }); setNewStatus(""); }}>Add status</Button>
          </div>
        </section>

        <section aria-label="Custom fields" className="space-y-2">
          <h3 className="text-sm font-semibold text-ink">Custom fields</h3>
          {cfg.fields.length === 0 && <p className="text-sm text-ink-muted">None yet. Add text, number, single select, date or cost columns.</p>}
          <ul className="space-y-1">
            {cfg.fields.map((f) => (
              <li key={f.id} className="flex items-center gap-2 text-sm"><span className="font-medium">{f.name}</span><span className="text-ink-muted">{TYPE_LABEL[f.type]}{f.options.length ? `: ${f.options.join(", ")}` : ""}</span>
                <Button size="sm" aria-label={`Remove field ${f.name}`} onClick={() => save({ ...cfg, fields: cfg.fields.filter((x) => x.id !== f.id) })}>Remove</Button></li>
            ))}
          </ul>
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Field name"><Input aria-label="New field name" value={fName} className="h-9 px-2 text-sm" onChange={(e) => setFName(e.target.value)} placeholder="Vendor" /></Field>
            <Field label="Type"><Select aria-label="New field type" value={fType} className="h-9 px-2 text-sm" onChange={(e) => setFType(e.target.value as FieldType)}>{FIELD_TYPES.map((t) => <option key={t} value={t}>{TYPE_LABEL[t]}</option>)}</Select></Field>
            {fType === "select" && <Field label="Options" hint="Comma separated"><Input aria-label="New field options" value={fOpts} className="h-9 px-2 text-sm" onChange={(e) => setFOpts(e.target.value)} placeholder="Low, Medium, High" /></Field>}
            <Button disabled={!fName.trim() || (fType === "select" && !fOpts.trim())} onClick={() => {
              save({ ...cfg, fields: [...cfg.fields, { id: statusKey(fName, cfg.fields.map((f) => f.id)), name: fName.trim(), type: fType, options: fType === "select" ? fOpts.split(",").map((o) => o.trim()).filter(Boolean) : [] }] });
              setFName(""); setFOpts("");
            }}>Add field</Button>
          </div>
        </section>

        <section aria-label="Shutdown windows" className="space-y-2">
          <h3 className="text-sm font-semibold text-ink">Shutdown windows (shaded on the timeline)</h3>
          <ul className="space-y-1">
            {cfg.windows.map((w, i) => (
              <li key={`${w.start}-${i}`} className="flex items-center gap-2 text-sm"><span>{w.label}: {w.start} to {w.end}</span>
                <Button size="sm" aria-label={`Remove window ${w.label}`} onClick={() => save({ ...cfg, windows: cfg.windows.filter((_, n) => n !== i) })}>Remove</Button></li>
            ))}
          </ul>
          <div className="flex flex-wrap items-end gap-2">
            <Field label="From"><Input aria-label="Window start" type="date" value={wStart} className="h-9 px-2 text-sm" onChange={(e) => setWStart(e.target.value)} /></Field>
            <Field label="To"><Input aria-label="Window end" type="date" value={wEnd} className="h-9 px-2 text-sm" onChange={(e) => setWEnd(e.target.value)} /></Field>
            <Field label="Name"><Input aria-label="Window name" value={wLabel} className="h-9 px-2 text-sm" onChange={(e) => setWLabel(e.target.value)} /></Field>
            <Button disabled={!wStart || !wEnd || wEnd < wStart} onClick={() => { save({ ...cfg, windows: [...cfg.windows, { start: wStart, end: wEnd, label: wLabel.trim() || "Shutdown window" }] }); setWStart(""); setWEnd(""); }}>Add window</Button>
          </div>
        </section>
      </div>
    </details>
  );
}
