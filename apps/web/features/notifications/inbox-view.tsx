"use client";
/**
 * /alerts/inbox (briefs 182, 258): one list for alerts, notifications, review items waiting for me and changes on my line.
 * Each item: what happened, where, when, one button that opens the record, Done and Snooze (keys e / s, swipe on a
 * phone). Repeats fold into one row ("Line 3 jam x6 since 7:10"); group by time or by line. Quiet hours and off-shift
 * follow my shift: only safety and critical items break through, and they say why. With the daily digest on, the rest
 * arrives as one digest. Done is kept 30 days; a snooze comes back by itself. Opens on the view that fits my role.
 */
import Link from "next/link";
import { useMemo, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, ButtonLink, Card, CardHeader, cx, EmptyState, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { ROLE_LABEL } from "@/features/roles";
import { getMyModes, saveMyModes } from "./api";
import {
  buildDigest, doneItems, groupByDay, groupByLine, groupRepeats, lineOptions, snoozedItems, TYPE_LABEL, TYPES, visibleItems, DONE_DAYS,
  type InboxFilter, type InboxGroup, type InboxItem, type InboxType,
} from "./inbox-logic";
import { InboxRow, timeLabel } from "./inbox-row";
import { useInbox } from "./use-inbox";

type Tab = "open" | "snoozed" | "done";
type Order = "time" | "line";

export function InboxView() {
  const { data, now, done, snoozed, open, view, role, quiet, deliver, markDone, snooze, reopen } = useInbox();
  const [tab, setTab] = useState<Tab>("open");
  const [order, setOrder] = useState<Order>("time");
  const [line, setLine] = useState<string>("");   // "" = the role's own view
  const [type, setType] = useState<InboxType | "all">("all");
  const [error, setError] = useState<unknown>(null);
  const [eachItem, setEachItem] = useState(false);
  const [digestOn, setDigestOn] = useState<boolean | null>(null);   // null: as saved

  const filter: InboxFilter = { line: line || undefined, type };
  const everything = line === "all";
  const effective = everything ? { topics: null, lineId: null } : view;
  const lines = useMemo(() => lineOptions(data?.items ?? []), [data]);
  const shownOpen = open ? visibleItems(open, effective, filter) : null;
  const kept = useMemo(() => (now ? doneItems(done, now) : []), [done, now]);
  const shownDone = visibleItems(kept, { topics: null, lineId: null }, filter);
  const asleep = useMemo(() => (now ? snoozedItems(snoozed, now) : []), [snoozed, now]);
  const shownSnoozed = visibleItems(asleep, { topics: null, lineId: null }, filter).sort((a, b) => (snoozed[a.id].until < snoozed[b.id].until ? -1 : 1));
  const roleNote = role && (view.topics || view.lineId) && !everything;
  const digestMode = digestOn ?? data?.digestMode ?? false;

  // Digest mode: what breaks through stays a row, the rest is one digest. "Show each item" turns it off for this visit.
  const digestFold = digestMode && !eachItem && !!shownOpen && !!now;
  const rowItems = shownOpen && digestFold ? shownOpen.filter((i) => deliver(i).breaksThrough) : shownOpen;
  const digestItems = shownOpen && digestFold ? shownOpen.filter((i) => !deliver(i).breaksThrough) : [];
  const digest = digestFold && digestItems.length > 0 ? buildDigest(digestItems, now!) : null;
  const groups = rowItems ? groupRepeats(rowItems) : null;
  const needMe = shownOpen ? shownOpen.filter((i) => !i.fyi).length : 0;

  async function act(fn: () => Promise<unknown>) {
    setError(null);
    try { await fn(); } catch (e) { setError(e); }
  }
  const finish = (items: InboxItem[]) => act(() => markDone(items));
  const sleep = (items: InboxItem[], until: Date) => act(() => snooze(items, until));
  async function toggleDigest() {
    const next = !digestMode;
    setDigestOn(next); setEachItem(false);
    await act(async () => { const cur = await getMyModes(); await saveMyModes({ in_app: next ? "digest" : "everything" }, cur.phone ?? ""); });
  }

  const row = (g: InboxGroup, extra: Partial<React.ComponentProps<typeof InboxRow>> = {}) => (
    <InboxRow key={g.key} group={g} now={now!} calendar={data?.calendar ?? null} delivery={deliver(g.latest)} {...extra} />
  );
  const rows = (gs: InboxGroup[]) => gs.map((g) => row(g, { onDone: (items) => void finish(items), onSnooze: (items, until) => void sleep(items, until) }));
  const section = (title: string, gs: InboxGroup[]) => gs.length === 0 ? null : (
    <section aria-label={title} key={title}>
      <h3 className="border-b border-line bg-surface-sunken px-4 py-1.5 text-xs font-semibold text-ink-muted">{title}</h3>
      <ul>{rows(gs)}</ul>
    </section>
  );

  return (
    <div className="mx-auto max-w-[1100px]">
      <PageHeader
        title="Inbox"
        description="What needs your attention in one place: alerts, notifications, review items waiting for you and changes on your line."
        actions={<>
          <Button aria-pressed={digestMode} onClick={() => void toggleDigest()}>{digestMode ? "Daily digest: on" : "Daily digest: off"}</Button>
          <ButtonLink href="/alerts/digest">Daily digest preview</ButtonLink>
          <Button variant="primary" disabled={!shownOpen?.length} onClick={() => shownOpen && void finish(shownOpen)}>Mark all done</Button>
        </>}
      />
      {error != null && <ErrorNotice error={error} className="mb-4" />}
      {data && data.failed.length > 0 && (
        <p role="status" className="mb-3 rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink-muted">
          Could not load {data.failed.join(", ")} just now. The rest is shown.
        </p>
      )}
      {quiet && (
        <p role="status" data-testid="quiet-note" className="mb-3 rounded-md border border-line bg-surface-sunken px-3 py-2 text-sm text-ink-muted">
          {quiet === "quiet-hours" ? "Quiet hours are on" : "You are off shift"}: only safety and critical items are counted and shown to you right away. The rest is held here and not counted.{" "}
          <Link href="/settings/notifications" className="underline">Change quiet hours</Link>
        </p>
      )}

      <Card>
        <CardHeader title={tab === "open" ? "Needs attention" : tab === "snoozed" ? "Snoozed" : "Done"}
          subtitle={tab === "done" ? `Kept for ${DONE_DAYS} days.` : tab === "open" ? `${needMe} need${needMe === 1 ? "s" : ""} you. FYI items are listed but not counted.` : "They come back by themselves."} />
        <div className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-2">
          <div role="group" aria-label="Show" className="flex gap-1">
            {(["open", "snoozed", "done"] as const).map((t) => (
              <button key={t} type="button" aria-pressed={tab === t} onClick={() => setTab(t)}
                className={cx("h-10 rounded-md px-3 text-sm md:h-8", tab === t ? "bg-accent-soft font-medium text-accent-strong" : "text-ink-muted hover:bg-surface-sunken hover:text-ink")}>
                {t === "open" ? `Open${shownOpen ? ` (${shownOpen.length})` : ""}` : t === "snoozed" ? `Snoozed (${shownSnoozed.length})` : `Done (${shownDone.length})`}
              </button>
            ))}
          </div>
          <label className="flex items-center gap-2 text-sm text-ink-muted">Group by
            <Select aria-label="Group by" className="w-auto min-w-28" value={order} onChange={(e) => setOrder(e.target.value as Order)}>
              <option value="time">Time</option>
              <option value="line">Line</option>
            </Select>
          </label>
          <label className="flex items-center gap-2 text-sm text-ink-muted">Line
            <Select aria-label="Line" className="w-auto min-w-40" value={line} onChange={(e) => setLine(e.target.value)}>
              <option value="">{roleNote && view.lineId ? "My line" : "Default for my role"}</option>
              <option value="all">All lines</option>
              {lines.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </Select>
          </label>
          <label className="flex items-center gap-2 text-sm text-ink-muted">Type
            <Select aria-label="Type" className="w-auto min-w-36" value={type} onChange={(e) => setType(e.target.value as InboxType | "all")}>
              <option value="all">All types</option>
              {TYPES.map((t) => <option key={t} value={t}>{TYPE_LABEL[t]}</option>)}
            </Select>
          </label>
        </div>
        {roleNote && tab === "open" && (
          <p className="border-b border-line px-4 py-2 text-xs text-ink-muted" data-testid="role-note">
            Showing the {ROLE_LABEL[role].toLowerCase()} view. <button type="button" className="underline" onClick={() => setLine("all")}>Show everything</button>
          </p>
        )}
        {tab === "open" && (
          <p className="border-b border-line px-4 py-2 text-xs text-ink-muted" data-testid="key-help">
            Keys: <kbd>j</kbd> / <kbd>k</kbd> move, <kbd>e</kbd> done, <kbd>s</kbd> snooze. On a phone, swipe right for done, left to snooze.
          </p>
        )}

        {tab === "open" ? (
          !groups || !now ? <div className="space-y-2 p-4"><Skeleton className="h-12" /><Skeleton className="h-12" /><Skeleton className="h-12" /></div>
          : shownOpen!.length === 0 ? <EmptyState title="Nothing needs your attention" body="New alerts, reports, review items and changes show up here." />
          : <>
              {digest && (
                <section aria-label="Daily digest" data-testid="inbox-digest" className="border-b border-line px-4 py-3">
                  <h3 className="text-sm font-semibold text-ink">{digest.subject}</h3>
                  <p className="mt-0.5 text-xs text-ink-muted">Your daily digest is on, so these wait for it instead of arriving one by one.</p>
                  <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink">
                    {digest.sections.flatMap((s) => s.lines.map((l, i) => <li key={`${s.heading}${i}`}><Link href={l.href} className="underline">{l.text}</Link> <span className="text-ink-muted">({s.heading})</span></li>))}
                  </ul>
                  <div className="mt-2 flex gap-2">
                    <Button size="sm" onClick={() => setEachItem(true)}>Show each item</Button>
                    <Button size="sm" onClick={() => void finish(digestItems)}>Mark these done</Button>
                  </div>
                </section>
              )}
              {order === "line"
                ? groupByLine(groups).map((l) => section(l.line, l.groups))
                : (() => {
                    const g = groupByDay(groups.map((x) => x.latest), now);
                    const inToday = new Set(g.today.map((i) => i.id));
                    return <>{section("Today", groups.filter((x) => inToday.has(x.latest.id)))}{section("Earlier", groups.filter((x) => !inToday.has(x.latest.id)))}</>;
                  })()}
            </>
        ) : tab === "snoozed" ? (
          shownSnoozed.length === 0 ? <EmptyState title="Nothing snoozed" body="Snooze an item and it leaves the inbox until the time you choose." />
          : <ul>{shownSnoozed.map((i) => row(groupRepeats([i])[0], { backAt: new Date(snoozed[i.id].until), onReopen: () => void act(() => reopen(i.id)) }))}</ul>
        ) : shownDone.length === 0 ? <EmptyState title="Nothing done yet" body={`Items you mark done stay here for ${DONE_DAYS} days.`} />
          : <ul>{shownDone.map((i) => row(groupRepeats([i])[0], { onReopen: () => void act(() => reopen(i.id)) }))}</ul>}
      </Card>
      {tab === "open" && now && <p className="sr-only" aria-live="polite">{`Updated ${timeLabel(now.toISOString(), now)}`}</p>}
    </div>
  );
}
