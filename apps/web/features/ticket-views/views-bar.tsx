"use client";
/** Starter views, saved (personal and team) views, their share links, and which columns show. */
import { useState } from "react";
import { Chip } from "@/components/ui/page-parts";
import { Button, Input } from "@/components/ui/primitives";
import { COLUMN_LABEL, COLUMNS, type Column, type Starter, type TicketView, type ViewConfig } from "./logic";

export function ViewsBar({ starters, views, counts, isOn, onApply, onSave, onDelete, canSave, columns, onColumns, error }: {
  starters: Starter[]; views: TicketView[]; counts: Map<string, number>; isOn: (c: ViewConfig) => boolean;
  onApply: (id: string, c: ViewConfig) => void; onSave: (name: string, scope: TicketView["scope"]) => void; onDelete: (id: string) => void;
  canSave: boolean; columns: Column[]; onColumns: (c: Column[]) => void; error: string;
}) {
  const [name, setName] = useState("");
  const [team, setTeam] = useState(false);
  const [copied, setCopied] = useState("");
  const active = [...views, ...starters].find((v) => isOn(v.config));
  const copy = async (id: string) => {
    const url = `${window.location.origin}/tickets?view=${encodeURIComponent(id)}`;
    try { await navigator.clipboard.writeText(url); setCopied("Link copied."); } catch { setCopied(url); }
  };
  return (
    <div className="space-y-2 border-t border-line pt-3">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Views">
        <span className="text-xs font-medium text-ink">Views</span>
        {starters.map((v) => <Chip key={v.id} on={isOn(v.config)} onClick={() => onApply(v.id, v.config)} count={counts.get(v.id) ?? 0}>{v.name}</Chip>)}
      </div>
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Saved filters">
        <span className="text-xs font-medium text-ink">Saved filters</span>
        {views.length === 0 && <span className="text-xs text-ink-muted">None yet. Set filters, name them, save.</span>}
        {views.map((v) => (
          <span key={v.id} className="inline-flex items-center gap-1">
            <Chip on={isOn(v.config)} onClick={() => onApply(v.id, v.config)}>{v.name}</Chip>
            {v.scope === "team" && <span className="text-xs text-ink-muted">team</span>}
            {v.mine && <button type="button" aria-label={`Delete saved filter ${v.name}`} onClick={() => onDelete(v.id)}
              className="h-10 w-8 rounded text-ink-muted hover:bg-surface-sunken hover:text-ink md:h-8">×</button>}
          </span>
        ))}
        {active && <Button size="sm" variant="ghost" onClick={() => void copy(active.id)}>Copy link</Button>}
        <form className="ml-auto flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim() && canSave) { onSave(name, team ? "team" : "personal"); setName(""); setTeam(false); } }}>
          <Input aria-label="Name for this filter" placeholder="Name it, e.g. Line 1 overdue" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} className="w-56" />
          <label className="flex min-h-10 items-center gap-1.5 text-xs text-ink-muted md:min-h-0"><input type="checkbox" checked={team} onChange={(e) => setTeam(e.target.checked)} />Team view</label>
          <Button type="submit" disabled={!name.trim() || !canSave}>Save filter</Button>
        </form>
      </div>
      <fieldset className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <legend className="sr-only">Columns</legend>
        <span aria-hidden className="text-xs font-medium text-ink">Columns</span>
        {COLUMNS.map((c) => (
          <label key={c} className="flex min-h-10 items-center gap-1.5 text-xs text-ink-muted md:min-h-0">
            <input type="checkbox" checked={columns.includes(c)} onChange={(e) => onColumns(COLUMNS.filter((x) => (x === c ? e.target.checked : columns.includes(x))))} />
            {COLUMN_LABEL[c]}
          </label>
        ))}
      </fieldset>
      {copied && <p role="status" className="text-xs text-ink-muted [overflow-wrap:anywhere]">{copied}</p>}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}
