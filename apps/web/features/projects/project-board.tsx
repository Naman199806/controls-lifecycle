"use client";
/** Board, Table and Timeline of one project (brief 201): saved, named views (several per project) on the same items, a
 *  filter bar with the ticket list's filters, and "+ Add item". Items are tickets (brief 195) or drafts. */
import { useMemo, useState } from "react";
import { Button, Card, Input, cx } from "@/components/ui/primitives";
import { useTickets, useToday, ME } from "@/features/tickets/store";
import { AddItem } from "./add-item";
import { BoardSettings } from "./board-settings";
import { BoardView } from "./board-view";
import { filterRows, toRows } from "./board-logic";
import { useBoard } from "./board-store";
import { DEFAULT_VIEW, type Layout, type MilestoneLite, type ViewConfig } from "./board-types";
import { FilterBar } from "./filter-bar";
import { TableView } from "./table-view";
import { TimelineView } from "./timeline-view";

const LAYOUTS: [Layout, string][] = [["board", "Board"], ["table", "Table"], ["timeline", "Timeline"]];

export function ProjectBoard({ projectId, title, milestones, initial = "board" }: { projectId: string; title: string; milestones: MilestoneLite[]; initial?: Layout }) {
  const api = useBoard(projectId, title);
  const { tickets } = useTickets();
  const today = useToday();
  const [layout, setLayout] = useState<Layout>(initial);
  const [cfg, setCfg] = useState<ViewConfig>(DEFAULT_VIEW);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const board = api.data.board;
  const rows = useMemo(() => toRows(api.data.items, tickets, board), [api.data.items, tickets, board]);
  const shown = useMemo(() => filterRows(rows, cfg.filters, today || "9999-12-31", ME), [rows, cfg.filters, today]);
  const active = api.data.views.find((v) => v.id === activeId) ?? null;
  const dirty = !!active && (active.layout !== layout || JSON.stringify(active.config) !== JSON.stringify(cfg));
  const pick = (l: Layout) => { setLayout(l); setActiveId(null); };
  if (!today) return null;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2" role="toolbar" aria-label="Views">
        {LAYOUTS.map(([l, label]) => (
          <button key={l} type="button" aria-pressed={layout === l && !active} onClick={() => pick(l)}
            className={cx("h-9 rounded-md border px-3 text-sm", layout === l && !active ? "border-accent bg-accent text-white" : "border-line bg-surface text-ink hover:bg-surface-sunken")}>{label}</button>
        ))}
        {api.data.views.length > 0 && <span className="mx-1 h-5 w-px bg-line" aria-hidden />}
        {api.data.views.map((v) => (
          <button key={v.id} type="button" aria-pressed={activeId === v.id} aria-label={`Saved view ${v.name}`} onClick={() => { setActiveId(v.id); setLayout(v.layout); setCfg(v.config); }}
            className={cx("h-9 rounded-md border px-3 text-sm", activeId === v.id ? "border-accent bg-accent text-white" : "border-line bg-surface text-ink hover:bg-surface-sunken")}>{v.name}</button>
        ))}
      </div>
      {api.error && <p role="alert" className="rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-ink">{api.error}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <FilterBar rows={rows} board={board} filters={cfg.filters} onChange={(filters) => setCfg({ ...cfg, filters })} />
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Input aria-label="View name" value={name} placeholder="Name this view" className="h-9 w-48 px-2 text-sm" onChange={(e) => setName(e.target.value)} />
        <Button size="sm" disabled={!name.trim()} onClick={() => { const v = api.saveView(name, layout, cfg); setActiveId(v.id); setName(""); }}>Save as new view</Button>
        {active && <Button size="sm" disabled={!dirty} onClick={() => api.updateView(active.id, { config: cfg })}>Update “{active.name}”</Button>}
        {active && <Button size="sm" onClick={() => { api.removeView(active.id); setActiveId(null); }}>Delete “{active.name}”</Button>}
        <p className="text-xs text-ink-muted" role="status">{shown.length} of {rows.length} items{dirty ? ". Unsaved changes to this view." : ""}</p>
      </div>
      {layout === "board" && <BoardView rows={shown} api={api} by={cfg.board_by} onBy={(board_by) => setCfg({ ...cfg, board_by })} today={today} tickets={tickets} me={ME} />}
      {layout === "table" && <TableView rows={shown} api={api} today={today} groupBy={cfg.group_by} sort={cfg.sort} onGroup={(group_by) => setCfg({ ...cfg, group_by })} onSort={(sort) => setCfg({ ...cfg, sort })} milestones={milestones} tickets={tickets} me={ME} />}
      {layout === "timeline" && (
        <>
          <TimelineView rows={shown} api={api} milestones={milestones} scale={cfg.scale} onScale={(scale) => setCfg({ ...cfg, scale })} today={today} />
          <Card className="px-4 py-3"><p className="mb-2 text-sm font-medium text-ink">Add an item</p><AddItem api={api} tickets={tickets} today={today} me={ME} /></Card>
        </>
      )}
      <BoardSettings api={api} />
    </div>
  );
}

