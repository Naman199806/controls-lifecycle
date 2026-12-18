"use client";
/** Meeting mode (brief 212, 241): full screen, one screen per agenda item. Attendance first, then each item in the owner's
 *  order with a timer, notes, and a one-step decision or action (an action becomes a ticket with an owner and a due date),
 *  then the summary. Arrow keys move, Esc leaves. Big targets so it works on a TV with a remote and on a phone. */
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge, Button, Input } from "@/components/ui/primitives";
import { ME, usePeople } from "@/features/tickets/store";
import { CaptureForm, CarriedList, ItemFacts } from "./agenda-parts";
import { stepScreen, typingTarget } from "./logic";
import { clock, screensOf, timerOf } from "./meeting-logic";
import type { Meeting, MeetingItem, Person } from "./meeting-types";
import { BookSection, LossesSection, ProjectsSection, SummarySection, TicketsSection } from "./sections";
import { SummaryView } from "./summary-view";
import type { MeetingApi } from "./use-meeting";
import type { Review } from "./types";

/** The matching section of the line's weekly review, shown under the facts when this is a line meeting. */
function ReportSection({ kind, review }: { kind: string; review: Review }) {
  switch (kind) {
    case "kpis": return <SummarySection r={review} />;
    case "losses": return <LossesSection r={review} />;
    case "projects": return <ProjectsSection r={review} />;
    case "tickets": return <TicketsSection r={review} />;
    case "book": return <BookSection r={review} />;
    default: return null;
  }
}

function Attendance({ m, api }: { m: Meeting; api: MeetingApi }) {
  const people = usePeople();
  const [extra, setExtra] = useState("");
  const here = new Map(m.attendees.map((a) => [String(a.id ?? a.name), a as unknown as Person]));
  const toggle = (p: Person) => {
    const next = new Map(here);
    if (next.has(p.id as string)) next.delete(p.id as string); else next.set(p.id as string, { id: p.id, name: p.name });
    void api.attendance([...next.values()]);
  };
  return (
    <div className="space-y-4">
      <p className="text-ink-muted">Tick who is here. Notes and actions are kept per person, and the summary goes to everyone who was there.</p>
      <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3" aria-label="Who is here">
        {people.map((p) => (
          <li key={p.id}>
            <label className="flex min-h-14 cursor-pointer items-center gap-3 rounded-md border border-line bg-surface px-4 text-lg">
              <input type="checkbox" className="h-6 w-6" checked={here.has(p.id)} onChange={() => toggle(p)} aria-label={`${p.name} is here`} />
              {p.name}{p.id === ME.id ? " (you)" : ""}
            </label>
          </li>
        ))}
      </ul>
      <form className="flex max-w-xl gap-2" aria-label="Add a guest" onSubmit={(e) => { e.preventDefault(); const n = extra.trim(); if (!n) return; void api.attendance([...here.values(), { id: null, name: n }]); setExtra(""); }}>
        <Input value={extra} onChange={(e) => setExtra(e.target.value)} placeholder="Someone not in the list" aria-label="Guest name" className="h-14 text-lg" maxLength={120} />
        <Button type="submit" className="h-14">Add guest</Button>
      </form>
      {m.attendees.filter((a) => !a.id).length > 0 && <p className="text-sm text-ink-muted">Guests: {m.attendees.filter((a) => !a.id).map((a) => String(a.name)).join(", ")}</p>}
    </div>
  );
}

function ItemScreen({ item, m, api, review, paused, onElapsed }: {
  item: MeetingItem; m: Meeting; api: MeetingApi; review?: Review; paused: boolean; onElapsed: (s: number) => void;
}) {
  const people = usePeople();
  // this screen is mounted per item (key), so its start values are read once
  const [notes, setNotes] = useState(item.notes);
  const [base] = useState(item.spent_seconds);
  const [elapsed, setElapsed] = useState(0);
  const elapsedRef = useRef(0);
  useEffect(() => {
    if (paused || m.status === "closed") return;
    const t = setInterval(() => { elapsedRef.current += 1; setElapsed(elapsedRef.current); onElapsed(elapsedRef.current); }, 1000);
    return () => clearInterval(t);
  }, [paused, m.status, item.id, onElapsed]);
  // the time and notes are written when the screen is left (and every 15 s), so a closed tab loses at most a moment
  const flush = useCallback(() => {
    const spent = base + elapsedRef.current;
    if (m.status === "closed") return;
    void api.patch(item.id, { notes, spent_seconds: spent });
  }, [api, item.id, notes, m.status, base]);
  const flushRef = useRef(flush);
  useEffect(() => { flushRef.current = flush; });
  useEffect(() => { const t = setInterval(() => flushRef.current(), 15000); return () => { clearInterval(t); flushRef.current(); }; }, [item.id]);
  const timer = timerOf(item.planned_seconds, base + elapsed);
  const locked = m.status === "closed";
  const mine = m.actions.filter((a) => a.item_id === item.id);
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <span data-testid="item-timer" data-over={timer.over} className={`rounded-md border px-3 py-1.5 text-xl font-semibold tabular-nums ${timer.over ? "border-danger text-danger" : "border-line text-ink"}`} role="timer" aria-label={`Time on this item: ${timer.text}`}>{timer.text}</span>
        <span className="text-sm text-ink-muted">Planned {clock(item.planned_seconds)}</span>
        <p className="text-sm text-ink-muted" data-testid="item-rule">Why it is here: {item.rule}</p>
      </div>
      {item.kind === "last_actions" ? <CarriedList meetingId={m.id} carried={m.carried} locked={locked} large onClosed={() => void api.reload()} /> : <ItemFacts item={item} large />}
      {review && <details className="rounded-md border border-line bg-surface p-3"><summary className="cursor-pointer text-sm font-medium">The numbers behind it</summary><div className="mt-3"><ReportSection kind={item.kind} review={review} /></div></details>}
      <label className="block text-sm font-medium text-ink">Notes
        <textarea value={notes} onChange={(e) => setNotes(e.target.value)} onBlur={flush} disabled={locked} rows={3} maxLength={4000} aria-label="Notes for this item"
          className="mt-1 w-full rounded-md border border-line-strong bg-surface p-3 text-lg" />
      </label>
      {!locked && <CaptureForm itemId={item.id} large onSave={async (c) => { await api.capture(c, people.find((p) => p.id === c.ownerId) ?? null); }} />}
      {mine.length > 0 && (
        <ul className="space-y-1 text-lg" aria-label="Recorded on this item">
          {mine.map((a) => <li key={a.id} data-captured={a.kind} className="rounded-md border border-line px-3 py-2"><Badge tone={a.kind === "action" ? "accent" : "info"}>{a.kind === "action" ? "Action" : "Decision"}</Badge> {a.text}{a.kind === "action" ? <span className="text-ink-muted"> · {a.owner_name}{a.due_on ? ` · due ${a.due_on}` : ""}{a.ticket_number ? ` · ${a.ticket_number}` : ""}</span> : null}</li>)}
        </ul>
      )}
    </div>
  );
}

export function MeetingMode({ api, review, onExit }: { api: MeetingApi; review?: Review; onExit: () => void }) {
  const m = api.meeting!;
  const screens = screensOf(m);
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);
  const [total, setTotal] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const n = screens.length;
  const go = useCallback((to: number) => setI(Math.max(0, Math.min(n - 1, to))), [n]);
  useEffect(() => {
    root.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { onExit(); return; }
      if (typingTarget(e.target as HTMLElement | null) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === " " && ["BUTTON", "INPUT"].includes((e.target as HTMLElement | null)?.tagName ?? "")) return;
      if (e.key.toLowerCase() === "p") { e.preventDefault(); setPaused((p) => !p); return; }
      const to = stepScreen(i, e.key, n);
      if (to == null) return;
      e.preventDefault();
      setI(to);
    };
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", onKey); document.body.style.overflow = prev; };
  }, [i, n, onExit]);
  const screen = screens[Math.min(i, n - 1)];
  const item = screen.key === "item" ? m.items.find((x) => x.id === screen.id) : undefined;
  const title = screen.key === "attendance" ? "Who is here?" : screen.key === "summary" ? "Summary" : item?.title ?? "";
  const planned = m.planned_seconds;
  const used = m.items.reduce((s, x) => s + x.spent_seconds, 0) + total;
  const onElapsed = useCallback((s: number) => setTotal(s), []);
  return (
    <div ref={root} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Weekly review meeting" data-testid="meeting" data-live={m.status}
      className="fixed inset-0 z-50 flex flex-col bg-canvas outline-none print:hidden">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface px-4 py-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-ink lg:text-xl">{m.scope_name} · week of {m.week_start}</p>
          <p className="text-xs text-ink-muted lg:text-base">Meeting {clock(used)} of {clock(planned)} planned{m.status === "closed" ? " · closed" : ""}</p>
        </div>
        <div className="flex items-center gap-2">
          <Button onClick={() => setPaused((p) => !p)} aria-pressed={paused} className="h-11 lg:h-14" aria-label={paused ? "Resume the timer" : "Pause the timer (P)"}>{paused ? "Resume" : "Pause"}</Button>
          <Button onClick={onExit} className="h-11 lg:h-14" aria-label="Leave meeting mode">Leave (Esc)</Button>
        </div>
      </header>
      <main className="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-8">
        <div className="mx-auto max-w-6xl space-y-4">
          <p data-testid="meeting-step" className="text-xs font-medium text-ink-muted lg:text-base">Screen {i + 1} of {n}</p>
          <h1 data-testid="meeting-title" className="text-2xl font-semibold text-ink sm:text-4xl">{title}</h1>
          {screen.key === "attendance" && <Attendance m={m} api={api} />}
          {item && <ItemScreen key={item.id} item={item} m={m} api={api} review={review} paused={paused} onElapsed={onElapsed} />}
          {screen.key === "summary" && (
            <div className="space-y-4">
              <SummaryView meeting={m} large onSent={() => void api.reload()} />
              {m.status !== "closed" && <Button variant="primary" onClick={() => void api.close()} className="h-14 text-lg">Close the meeting</Button>}
            </div>
          )}
        </div>
      </main>
      <nav aria-label="Meeting screens" className="flex items-center justify-between gap-3 border-t border-line bg-surface px-4 py-3">
        <Button onClick={() => go(i - 1)} disabled={i === 0} className="h-12 min-w-24 lg:h-16 lg:min-w-40 lg:text-xl" aria-label="Previous screen">← Back</Button>
        <ol className="hidden flex-wrap justify-center gap-1.5 sm:flex" aria-label="Screens">
          {screens.map((s, j) => <li key={j}><button type="button" onClick={() => go(j)} aria-label={`Go to screen ${j + 1}`} aria-current={j === i ? "step" : undefined} className={`h-3 w-8 rounded-full ${j === i ? "bg-accent-strong" : "bg-line-strong"}`} /></li>)}
        </ol>
        <Button onClick={() => go(i + 1)} disabled={i === n - 1} variant="primary" className="h-12 min-w-24 lg:h-16 lg:min-w-40 lg:text-xl" aria-label="Next screen">Next →</Button>
      </nav>
    </div>
  );
}
