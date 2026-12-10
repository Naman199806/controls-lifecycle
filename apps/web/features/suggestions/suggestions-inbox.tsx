"use client";
/**
 * The suggestions inbox (brief 154): a "Suggestions" filter in the Review queue (/review). Cards come from weekly
 * analyses of each line by fixed rules; each says why and cites its records. Accept opens the page where the person
 * does the work, filled in; reject asks why. Nothing changes until a person acts. Read-only toward plant systems.
 *
 * Exports `SuggestionsChip` (the filter chip, with its own open count) and `SuggestionsInbox` (the list).
 * Placement in features/review/review-view.tsx is an integration note in the PR.
 */
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, cx, EmptyState, Skeleton } from "@/components/ui/primitives";
import { Notice } from "@/features/tenants/settings-ui";
import { acceptSuggestion, listSuggestions, rejectSuggestion } from "./api";
import {
  KIND_TONE, MAX_REASON, NO_COUNTS, countsWithout, foundLabel, groupByLine, reasonProblem, recordsLabel, refKind,
  safeHref,
} from "./logic";
import type { Suggestion, SuggestionCounts } from "./types";

const enc = encodeURIComponent;

/** The Review queue's "Suggestions" chip, styled like the kind chips, with the open count. */
export function SuggestionsChip({ on, onSelect, count }: { on: boolean; onSelect: () => void; count?: number }) {
  const [loaded, setLoaded] = useState<number | null>(null);
  useEffect(() => {
    if (count !== undefined) return;
    let live = true;
    listSuggestions(undefined, 1).then((p) => { if (live) setLoaded(p.counts.all); }, () => {});
    return () => { live = false; };
  }, [count]);
  const n = count ?? loaded;
  return (
    <button type="button" aria-pressed={on} onClick={onSelect}
      className={cx("inline-flex h-10 shrink-0 items-center gap-2 rounded-md border px-3 text-sm font-medium transition-colors md:h-8",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
        on ? "border-accent bg-accent-soft text-accent-strong" : "border-line bg-surface text-ink hover:bg-surface-sunken")}>
      Suggestions
      <span className={cx("rounded px-1.5 text-xs tabular-nums", on ? "bg-surface text-accent-strong" : "bg-surface-sunken text-ink-muted")}>
        {n ?? "·"}
      </span>
    </button>
  );
}

function Records({ item }: { item: Suggestion }) {
  return (
    <details className="group rounded-md border border-line bg-surface-sunken/60 px-3 py-2">
      <summary className="flex min-h-8 cursor-pointer list-none items-center gap-1.5 text-xs font-medium text-ink-muted hover:text-ink">
        <span aria-hidden className="transition-transform group-open:rotate-90">›</span>
        {recordsLabel(item.citations.length)} and the rule
      </summary>
      {item.citations.length > 0 && (
        <ul className="mt-2 space-y-1 text-sm" aria-label="Records this suggestion cites">
          {item.citations.map((c) => (
            <li key={c.ref} className="flex flex-wrap items-baseline gap-x-2">
              <span className="text-xs text-ink-muted">{refKind(c.ref)}</span>
              <span className="text-ink">{c.label}</span>
              <span className="break-all font-mono text-[11px] text-ink-faint">{c.ref}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-2 text-xs text-ink-muted"><span className="font-medium text-ink">Rule:</span> {item.rule}</p>
    </details>
  );
}

function SuggestionCard({ item, now, busy, onAccept, onReject }: {
  item: Suggestion; now: number; busy: boolean; onAccept: () => void; onReject: (reason: string) => void;
}) {
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const problem = reasonProblem(reason);
  const label = item.action.label.charAt(0).toLowerCase() + item.action.label.slice(1);
  return (
    <li className="space-y-2.5 px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={KIND_TONE[item.kind]}>{item.kind_label}</Badge>
        <Badge tone="info">Rule suggestion</Badge>
        <span className="text-xs text-ink-faint" title={item.created_at}>{foundLabel(item.created_at, now)}</span>
      </div>
      <div className="space-y-1">
        <h3 className="text-sm font-semibold text-ink">{item.title}</h3>
        <p className="text-sm text-ink-muted">{item.why}</p>
      </div>
      <Records item={item} />
      {!rejecting ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" disabled={busy} onClick={onAccept}>Accept and {label}</Button>
          <Button disabled={busy} onClick={() => setRejecting(true)}>Reject</Button>
        </div>
      ) : (
        <form className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); if (!problem) onReject(reason.trim()); }}>
          <label htmlFor={`reject-${item.id}`} className="block text-xs font-medium text-ink">Why not? (required)</label>
          <textarea id={`reject-${item.id}`} autoFocus value={reason} maxLength={MAX_REASON} rows={2}
            onChange={(e) => setReason(e.target.value)} placeholder="Already handled, or the records are wrong"
            className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none md:max-w-xl" />
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="danger" disabled={busy || !!problem}>Reject</Button>
            <Button variant="ghost" onClick={() => { setRejecting(false); setReason(""); }}>Cancel</Button>
            {reason.length > 0 && problem && <span className="text-xs text-ink-muted">{problem}</span>}
          </div>
        </form>
      )}
    </li>
  );
}

function InboxSkeleton() {
  return (
    <div role="status" aria-label="Loading suggestions" className="space-y-4">
      {Array.from({ length: 2 }, (_, i) => (
        <Card key={i} className="space-y-3 px-4 py-3">
          <Skeleton className="h-4 w-40" /><Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/2" /><Skeleton className="h-8 w-48" />
        </Card>
      ))}
      <span className="sr-only">Loading suggestions…</span>
    </div>
  );
}

/** Open suggestions for every line, grouped by line, newest first. `onCounts` keeps the chip's number in step. */
export function SuggestionsInbox({ onCounts }: { onCounts?: (c: SuggestionCounts) => void }) {
  const router = useRouter();
  const [items, setItems] = useState<Suggestion[] | null>(null);
  const [counts, setCounts] = useState<SuggestionCounts>(NO_COUNTS);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [now, setNow] = useState(0);

  useEffect(() => {
    let live = true;
    listSuggestions().then((p) => {
      if (!live) return;
      setNow(Date.now()); setItems(p.items); setCursor(p.next_cursor); setCounts(p.counts); setLoadError(null);
    }, (e) => { if (live) setLoadError(e); });
    return () => { live = false; };
  }, []);
  useEffect(() => { onCounts?.(counts); }, [counts, onCounts]);

  async function loadMore() {
    if (!cursor) return;
    try {
      const p = await listSuggestions(cursor);
      setItems((cur) => [...(cur ?? []), ...p.items.filter((x) => !cur?.some((c) => c.id === x.id))]);
      setCursor(p.next_cursor);
    } catch (e) { setLoadError(e); }
  }

  async function accept(x: Suggestion) {
    setBusyId(x.id); setActionError(null); setNotice(null);
    try {
      const out = await acceptSuggestion(x.id);
      setItems((cur) => (cur ?? []).filter((i) => i.id !== x.id));
      setCounts((c) => countsWithout(c, x.kind));
      router.push(safeHref(out.href));
    } catch (e) {
      setActionError(e);
    } finally {
      setBusyId(null);
    }
  }

  async function reject(x: Suggestion, reason: string) {
    setBusyId(x.id); setActionError(null); setNotice(null);
    try {
      await rejectSuggestion(x.id, reason);
      setItems((cur) => (cur ?? []).filter((i) => i.id !== x.id));
      setCounts((c) => countsWithout(c, x.kind));
      setNotice(`Rejected "${x.title}". It will not be suggested again for 4 weeks.`);
    } catch (e) {
      setActionError(e);
    } finally {
      setBusyId(null);
    }
  }

  const groups = items ? groupByLine(items) : [];
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-ink-muted">
        Every Monday each line is checked by fixed rules: repeat stops worth a problem report, PMs to change, spares at
        risk and what changed this week. Each card cites its records. Accept opens the page with the action filled in;
        nothing changes until you act there.
      </p>
      {notice && <Notice tone="success">{notice}</Notice>}
      {actionError != null && <ErrorNotice error={actionError} />}
      {loadError != null ? <ErrorNotice error={loadError} /> : !items ? <InboxSkeleton /> : items.length === 0 ? (
        <EmptyState title="No suggestions right now"
          body="When the weekly check finds repeat stops, a PM worth changing, a spare at risk or a change in downtime on a line, a card lands here with its records." />
      ) : (
        <div className="space-y-4">
          {groups.map((g) => (
            <Card key={g.lineId} aria-label={`Suggestions for ${g.lineName}`}>
              <CardHeader title={g.lineName}
                subtitle={`${g.items.length} ${g.items.length === 1 ? "suggestion" : "suggestions"}`}
                actions={<ButtonLink size="sm" variant="ghost" href={`/lines/${enc(g.lineId)}`}>Open line</ButtonLink>} />
              <ul className="divide-y divide-line">
                {g.items.map((x) => (
                  <SuggestionCard key={x.id} item={x} now={now} busy={busyId === x.id}
                    onAccept={() => accept(x)} onReject={(r) => reject(x, r)} />
                ))}
              </ul>
            </Card>
          ))}
          {cursor && <Button size="sm" onClick={loadMore}>Load more</Button>}
        </div>
      )}
    </div>
  );
}
