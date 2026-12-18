"use client";
/**
 * One inbox row (brief 258): a single item or a folded repeat ("Line 3 jam ×6 since 7:10"), its one action, Done and
 * Snooze. Keyboard: e = done, s = snooze, j / k = next / previous row. Phone: swipe right = done, swipe left = snooze.
 */
import { useRef, useState, type KeyboardEvent, type TouchEvent } from "react";
import { Badge, Button, ButtonLink, Input } from "@/components/ui/primitives";
import {
  snoozePickError, snoozeUntil, SNOOZE_LABEL, TYPE_LABEL, type Delivered, type InboxGroup, type InboxItem, type ShiftCalendar, type SnoozeChoice,
} from "./inbox-logic";

export const timeLabel = (iso: string, now: Date) => {
  const d = new Date(iso);
  return d.toDateString() === now.toDateString() ? d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
};
const when = (d: Date, now: Date) => (d.toDateString() === now.toDateString() ? timeLabel(d.toISOString(), now)
  : `${d.toLocaleDateString("en-US", { weekday: "short" })} ${d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })}`);

const SWIPE_PX = 80;
const CHOICES: SnoozeChoice[] = ["1h", "end-of-shift", "tomorrow"];

/** Move focus to the next or previous inbox row on the page. */
function moveFocus(from: HTMLElement, step: 1 | -1) {
  const rows = [...document.querySelectorAll<HTMLElement>('[data-testid="inbox-item"]')];
  const next = rows[rows.indexOf(from) + step];
  next?.focus();
}

function SnoozeMenu({ now, calendar, onPick, onClose }: { now: Date; calendar: ShiftCalendar | null; onPick: (until: Date) => void; onClose: () => void }) {
  const [custom, setCustom] = useState("");
  const [error, setError] = useState<string | null>(null);
  const pick = () => {
    const until = custom ? new Date(custom) : null;
    const err = snoozePickError(until, now);
    if (err) setError(err); else onPick(until!);
  };
  return (
    <div role="group" aria-label="Snooze until" data-testid="snooze-menu" className="basis-full rounded-md border border-line bg-surface-sunken p-2"
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      <div className="flex flex-wrap items-center gap-2">
        {CHOICES.map((c, i) => (
          <Button key={c} size="sm" autoFocus={i === 0} onClick={() => onPick(snoozeUntil(c, now, calendar?.shifts ?? null, calendar?.tz ?? null))}>{SNOOZE_LABEL[c]}</Button>
        ))}
        <label className="flex items-center gap-2 text-sm text-ink-muted">Pick a time
          <Input type="datetime-local" aria-label="Pick a time" className="w-auto" value={custom} onChange={(e) => { setCustom(e.target.value); setError(null); }} />
        </label>
        <Button size="sm" variant="primary" onClick={pick}>Snooze</Button>
        <Button size="sm" variant="ghost" onClick={onClose}>Cancel</Button>
      </div>
      {error && <p role="alert" className="mt-1 text-xs text-danger">{error}</p>}
    </div>
  );
}

export interface RowProps {
  group: InboxGroup;
  now: Date;
  calendar: ShiftCalendar | null;
  delivery: Delivered;
  onDone?: (items: InboxItem[]) => void;
  onSnooze?: (items: InboxItem[], until: Date) => void;
  onReopen?: () => void;
  /** Set for the Snoozed list: when it comes back. */
  backAt?: Date;
}

export function InboxRow({ group, now, calendar, delivery, onDone, onSnooze, onReopen, backAt }: RowProps) {
  const item = group.latest;
  const [menu, setMenu] = useState(false);
  const [all, setAll] = useState(false);
  const touch = useRef<{ x: number; y: number } | null>(null);
  const where = [item.lineName, item.machine].filter(Boolean).join(" · ") || "Whole plant";
  const title = group.count > 1 ? `${item.text} ×${group.count} since ${timeLabel(group.since, now)}` : item.text;

  const done = (el: HTMLElement) => {
    if (!onDone) return;
    const rows = [...document.querySelectorAll<HTMLElement>('[data-testid="inbox-item"]')];
    const after = rows[rows.indexOf(el) + 1] ?? rows[rows.indexOf(el) - 1];
    onDone(group.items);
    // The finished row is gone on the next paint: keep the person's place in the list.
    requestAnimationFrame(() => requestAnimationFrame(() => { if (after?.isConnected) after.focus(); }));
  };
  const key = (e: KeyboardEvent<HTMLLIElement>) => {
    const t = e.target as HTMLElement;
    if (e.metaKey || e.ctrlKey || e.altKey || t.closest("input, select, textarea, [role=group]")) return;
    if (e.key === "e" && onDone) { e.preventDefault(); done(e.currentTarget); }
    else if (e.key === "s" && onSnooze) { e.preventDefault(); setMenu(true); }
    else if (e.key === "j") { e.preventDefault(); moveFocus(e.currentTarget, 1); }
    else if (e.key === "k") { e.preventDefault(); moveFocus(e.currentTarget, -1); }
  };
  const start = (e: TouchEvent) => { touch.current = { x: e.touches[0].clientX, y: e.touches[0].clientY }; };
  const end = (e: TouchEvent<HTMLLIElement>) => {
    const s = touch.current; touch.current = null;
    if (!s) return;
    const dx = e.changedTouches[0].clientX - s.x, dy = e.changedTouches[0].clientY - s.y;
    if (Math.abs(dx) < SWIPE_PX || Math.abs(dx) < 2 * Math.abs(dy)) return;
    if (dx > 0 && onDone) done(e.currentTarget); else if (dx < 0 && onSnooze) setMenu(true);
  };

  return (
    <li data-testid="inbox-item" tabIndex={0} aria-keyshortcuts={onDone ? "e s j k" : undefined} onKeyDown={key} onTouchStart={start} onTouchEnd={end}
      className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-3 last:border-b-0 focus-visible:bg-surface-sunken focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent">
      <div className="min-w-0 flex-1 basis-64">
        <p className="text-sm font-medium text-ink">{title}</p>
        <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted">
          {item.severity === "safety" && <Badge tone="danger">Safety</Badge>}
          {item.severity === "critical" && <Badge tone="accent">Critical</Badge>}
          <Badge>{TYPE_LABEL[item.type].replace(/s$/, "")}</Badge>
          {item.fyi && <Badge>FYI</Badge>}
          <span>{where}</span>
          <span aria-hidden>·</span>
          <time dateTime={item.at}>{timeLabel(item.at, now)}</time>
          {backAt && <span data-testid="snoozed-until">Back {when(backAt, now)}</span>}
        </p>
        {delivery.why && <p data-testid="delivery-why" className={delivery.breaksThrough ? "mt-1 text-xs font-medium text-ink" : "mt-1 text-xs text-ink-muted"}>{delivery.why}</p>}
        {group.count > 1 && (
          <button type="button" className="mt-1 text-xs underline" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "Hide the repeats" : `Show all ${group.count}`}</button>
        )}
        {all && (
          <ul className="mt-1 list-disc pl-5 text-xs text-ink-muted" data-testid="group-members">
            {group.items.map((i) => <li key={i.id}>{timeLabel(i.at, now)}: {i.text}</li>)}
          </ul>
        )}
      </div>
      <div className="flex items-center gap-2">
        <ButtonLink href={item.action.href} variant="primary" size="sm">{item.action.label}</ButtonLink>
        {onDone && <Button size="sm" onClick={(e) => done(e.currentTarget.closest("li")!)} aria-label={`Mark done: ${title}`} aria-keyshortcuts="e">Mark done</Button>}
        {onSnooze && <Button size="sm" onClick={() => setMenu(!menu)} aria-expanded={menu} aria-label={`Snooze: ${title}`} aria-keyshortcuts="s">Snooze</Button>}
        {onReopen && <Button size="sm" onClick={onReopen} aria-label={`${backAt ? "Bring back now" : "Move back to inbox"}: ${title}`}>{backAt ? "Bring back" : "Move back"}</Button>}
      </div>
      {menu && onSnooze && now && (
        <SnoozeMenu now={now} calendar={calendar} onClose={() => setMenu(false)} onPick={(until) => { setMenu(false); onSnooze(group.items, until); }} />
      )}
    </li>
  );
}
