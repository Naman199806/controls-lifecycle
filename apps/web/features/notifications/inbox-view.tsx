"use client";
/**
 * /alerts/inbox (brief 182): one list for alerts, notifications, review items waiting for me and changes on my line.
 * Each item: what happened, where, when, and one button that opens the record. Today / Earlier, filter by line and
 * type, mark done (one or all). Done items stay findable for 30 days. Opens on the view that fits my role.
 */
import Link from "next/link";
import { useMemo, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, cx, EmptyState, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { ROLE_LABEL } from "@/features/roles";
import {
  doneItems, groupByDay, lineOptions, TYPE_LABEL, TYPES, visibleItems, DONE_DAYS, type InboxFilter, type InboxItem, type InboxType,
} from "./inbox-logic";
import { useInbox } from "./use-inbox";

const timeLabel = (iso: string, now: Date) => {
  const d = new Date(iso);
  const sameDay = d.toDateString() === now.toDateString();
  return sameDay ? d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
};

function Row({ item, now, onDone, onReopen }: { item: InboxItem; now: Date; onDone?: () => void; onReopen?: () => void }) {
  const where = [item.lineName, item.machine].filter(Boolean).join(" · ") || "Whole plant";
  return (
    <li data-testid="inbox-item" className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-3 last:border-b-0">
      <div className="min-w-0 flex-1 basis-64">
        <p className="text-sm font-medium text-ink">{item.text}</p>
        <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-ink-muted">
          <Badge>{TYPE_LABEL[item.type].replace(/s$/, "")}</Badge>
          <span>{where}</span>
          <span aria-hidden>·</span>
          <time dateTime={item.at}>{timeLabel(item.at, now)}</time>
        </p>
      </div>
      <div className="flex items-center gap-2">
        <ButtonLink href={item.action.href} variant="primary" size="sm">{item.action.label}</ButtonLink>
        {onDone && <Button size="sm" onClick={onDone} aria-label={`Mark done: ${item.text}`}>Mark done</Button>}
        {onReopen && <Button size="sm" onClick={onReopen} aria-label={`Move back to inbox: ${item.text}`}>Move back</Button>}
      </div>
    </li>
  );
}

function Group({ title, items, now, onDone }: { title: string; items: InboxItem[]; now: Date; onDone: (i: InboxItem) => void }) {
  if (items.length === 0) return null;
  return (
    <section aria-label={title}>
      <h3 className="border-b border-line bg-surface-sunken px-4 py-1.5 text-xs font-semibold uppercase tracking-wide text-ink-muted">{title}</h3>
      <ul>{items.map((i) => <Row key={i.id} item={i} now={now} onDone={() => onDone(i)} />)}</ul>
    </section>
  );
}

export function InboxView() {
  const { data, now, done, open, view, role, quiet, markDone, reopen } = useInbox();
  const [tab, setTab] = useState<"open" | "done">("open");
  const [line, setLine] = useState<string>("");   // "" = the role's own view
  const [type, setType] = useState<InboxType | "all">("all");
  const [error, setError] = useState<unknown>(null);

  const filter: InboxFilter = { line: line || undefined, type };
  const everything = line === "all";
  const effective = everything ? { topics: null, lineId: null } : view;
  const lines = useMemo(() => lineOptions(data?.items ?? []), [data]);
  const shownOpen = open ? visibleItems(open, effective, filter) : null;
  const kept = useMemo(() => (now ? doneItems(done, now) : []), [done, now]);
  const shownDone = visibleItems(kept, { topics: null, lineId: null }, filter);
  const groups = shownOpen && now ? groupByDay(shownOpen, now) : null;
  const roleNote = role && (view.topics || view.lineId) && !everything;

  async function finish(items: InboxItem[]) {
    setError(null);
    try { await markDone(items); } catch (e) { setError(e); }
  }

  return (
    <div className="mx-auto max-w-[1100px]">
      <PageHeader
        title="Inbox"
        description="What needs your attention in one place: alerts, notifications, review items waiting for you and changes on your line."
        actions={<>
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
          Quiet hours are on: the bell count is muted and email is held. Items still collect here. <Link href="/settings/notifications" className="underline">Change quiet hours</Link>
        </p>
      )}

      <Card>
        <CardHeader title={tab === "open" ? "Needs attention" : "Done"} subtitle={tab === "done" ? `Kept for ${DONE_DAYS} days.` : undefined} />
        <div className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-2">
          <div role="group" aria-label="Show" className="flex gap-1">
            {(["open", "done"] as const).map((t) => (
              <button key={t} type="button" aria-pressed={tab === t} onClick={() => setTab(t)}
                className={cx("h-10 rounded-md px-3 text-sm md:h-8", tab === t ? "bg-accent-soft font-medium text-accent-strong" : "text-ink-muted hover:bg-surface-sunken hover:text-ink")}>
                {t === "open" ? `Open${shownOpen ? ` (${shownOpen.length})` : ""}` : `Done (${shownDone.length})`}
              </button>
            ))}
          </div>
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

        {tab === "open" ? (
          !groups ? <div className="space-y-2 p-4"><Skeleton className="h-12" /><Skeleton className="h-12" /><Skeleton className="h-12" /></div>
          : shownOpen!.length === 0 ? <EmptyState title="Nothing needs your attention" body="New alerts, reports, review items and changes show up here." />
          : <>
              <Group title="Today" items={groups.today} now={now!} onDone={(i) => void finish([i])} />
              <Group title="Earlier" items={groups.earlier} now={now!} onDone={(i) => void finish([i])} />
            </>
        ) : shownDone.length === 0 ? <EmptyState title="Nothing done yet" body={`Items you mark done stay here for ${DONE_DAYS} days.`} />
          : <ul>{shownDone.map((i) => <Row key={i.id} item={i} now={now ?? new Date(0)} onReopen={() => reopen(i.id)} />)}</ul>}
      </Card>
    </div>
  );
}
