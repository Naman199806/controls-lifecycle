"use client";
/** The timeline (brief 201): items with a start and/or due date as bars by week or month, milestones as markers, a "today"
 *  line, shutdown windows shaded. Drag a bar to move its dates; with a keyboard focus a bar and press the left or right
 *  arrow to move it a day. On a phone it is a read-only list (a drag on a small touch screen would fight the scroll). */
import { useRef, useState } from "react";
import { Card, Select, cx } from "@/components/ui/primitives";
import { dragDays, shiftDates, timelineLayout } from "./board-logic";
import { NumberTag } from "./board-bits";
import type { BoardApi } from "./board-store";
import type { MilestoneLite, Row, Scale } from "./board-types";

export function TimelineView({ rows, api, milestones, scale, onScale, today }: { rows: Row[]; api: BoardApi; milestones: MilestoneLite[]; scale: Scale; onScale: (s: Scale) => void; today: string }) {
  const t = timelineLayout(rows, milestones, api.data.board.windows, scale, today);
  const trackRef = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<{ id: string; x0: number; dx: number } | null>(null);
  const byId = new Map(rows.map((r) => [r.id, r]));
  const scheduled = rows.filter((r) => r.start_on || r.due_on);
  const barOf = new Map(t.bars.map((b) => [b.id, b]));
  const move = (r: Row, days: number) => { if (days !== 0) api.updateItem(r.id, shiftDates(r, days)); };

  const end = (id: string) => {
    const r = byId.get(id), w = trackRef.current?.getBoundingClientRect().width ?? 0;
    if (r && drag) move(r, dragDays(drag.dx, w, t.days));
    setDrag(null);
  };
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm text-ink">Scale
          <Select aria-label="Timeline scale" value={scale} className="h-9 w-auto px-2 text-sm" onChange={(e) => onScale(e.target.value as Scale)}>
            <option value="week">By week</option><option value="month">By month</option></Select></label>
        <p className="text-xs text-ink-muted">{t.lo} to {t.hi}. Drag a bar to move its dates, or focus it and use the arrow keys.</p>
      </div>

      <div className="hidden md:block" aria-label="Timeline chart" role="group">
        <div className="grid grid-cols-[14rem_1fr] gap-x-3">
          <div />
          <div ref={trackRef} className="relative h-9 border-b border-line">
            {t.ticks.map((k) => <span key={k.label} style={{ left: `${k.at}%` }} className="absolute top-0 border-l border-line pl-1 text-[11px] text-ink-muted">{k.label}</span>)}
            {t.markers.map((m) => (
              <span key={m.id} data-testid="milestone-marker" title={`${m.title}${m.done ? " (done)" : m.overdue ? " (overdue)" : ""}`} style={{ left: `${m.at}%` }}
                className={cx("absolute bottom-0 h-3 w-3 -translate-x-1/2 rotate-45", m.done ? "bg-success" : m.overdue ? "bg-danger" : "bg-accent")}><span className="sr-only">Milestone {m.title}</span></span>
            ))}
          </div>
          {scheduled.map((r) => {
            const b = barOf.get(r.id)!;
            const dx = drag?.id === r.id ? drag.dx : 0;
            return (
              <div key={r.id} className="contents">
                <div className="flex min-w-0 items-center gap-2 py-1.5 pr-2 text-sm"><NumberTag r={r} /><span className="truncate" title={r.title}>{r.title}</span></div>
                <div className="relative h-9 border-b border-line/60" data-testid="timeline-row">
                  {t.windows.map((s) => <span key={s.label + s.left} aria-hidden style={{ left: `${s.left}%`, width: `${s.width}%` }} className="absolute inset-y-0 bg-warning/15" />)}
                  {t.today !== null && <span aria-hidden style={{ left: `${t.today}%` }} className="absolute inset-y-0 w-px bg-danger/60" />}
                  <button type="button" data-testid="timeline-bar" aria-label={`${r.title}: ${r.start_on ?? "no start"} to ${r.due_on ?? "no due date"}. Arrow keys move it a day.`}
                    style={{ left: `calc(${b.left}% + ${dx}px)`, width: `${b.width}%`, touchAction: "none" }}
                    className={cx("absolute top-1.5 h-6 min-w-2 cursor-grab rounded text-left text-[11px] text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent",
                      b.done ? "bg-success" : b.overdue ? "bg-danger" : "bg-accent")}
                    onPointerDown={(e) => { (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId); setDrag({ id: r.id, x0: e.clientX, dx: 0 }); }}
                    onPointerMove={(e) => { if (drag?.id === r.id) setDrag({ ...drag, dx: e.clientX - drag.x0 }); }}
                    onPointerUp={() => end(r.id)} onPointerCancel={() => setDrag(null)}
                    onKeyDown={(e) => { if (e.key === "ArrowLeft") { e.preventDefault(); move(r, -1); } if (e.key === "ArrowRight") { e.preventDefault(); move(r, 1); } }} />
                </div>
              </div>
            );
          })}
        </div>
        {scheduled.length === 0 && <p className="py-6 text-center text-sm text-ink-muted">No item has a date yet. Set start and due dates in the table, or on a card.</p>}
        {t.windows.length > 0 && <p className="mt-2 text-xs text-ink-muted">Shaded: {t.windows.map((w) => w.label).join(", ")}. The red line is today.</p>}
      </div>

      <div className="md:hidden">
        <p className="mb-2 text-xs text-ink-muted">The timeline can be moved on a larger screen. Here it is read-only.</p>
        <ol aria-label="Timeline list" className="space-y-2">
          {[...scheduled].sort((a, b) => (a.start_on ?? a.due_on ?? "").localeCompare(b.start_on ?? b.due_on ?? "")).map((r) => (
            <li key={r.id}><Card className="px-3 py-2"><div className="flex items-center gap-2"><NumberTag r={r} /><span className="text-sm font-medium text-ink">{r.title}</span></div>
              <p className="text-xs text-ink-muted">{r.start_on ? `${r.start_on} to ` : "Due "}{r.due_on ?? ""}</p></Card></li>
          ))}
          {milestones.map((m) => <li key={m.id} className="text-xs text-ink-muted">Milestone: {m.title}, {m.due_date}{m.done_on ? " (done)" : ""}</li>)}
        </ol>
      </div>
      {t.unscheduled.length > 0 && (
        <p className="text-sm text-ink-muted" data-testid="unscheduled">No dates yet ({t.unscheduled.length}): {t.unscheduled.map((r) => r.title).join(", ")}.</p>
      )}
    </div>
  );
}
