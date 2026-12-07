"use client";
import { useEffect, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CatalogNo, cx, EmptyState, PageHeader, Skeleton, StatusPill } from "@/components/ui/primitives";
import { Notice } from "@/features/tenants/settings-ui";
import type { ReviewItem } from "@/lib/types";
import { confirmProposal, listPending, rejectProposal } from "./api";
import {
  ageLabel, confidenceLabel, confirmBlock, highlightSegments, isTypingTarget, moveSelection, nextAfterRemoval, payloadOf,
  quoteTerms, removeOptimistic, safeHttpUrl, sourceDomain, sourceUrl, supportingQuote,
} from "./logic";

const BAR = { high: "bg-success", medium: "bg-accent", low: "bg-danger" } as const;
const AI_LABEL = "AI suggestion · needs review";

function ConfidenceBar({ value, wide = false }: { value: number; wide?: boolean }) {
  const { pct, level } = confidenceLabel(value);
  return (
    <span className="inline-flex items-center gap-2" title={`Model confidence (${level})`}>
      <span role="img" aria-label={`Confidence ${pct}, ${level}`} className={cx("h-1.5 overflow-hidden rounded-full bg-surface-sunken", wide ? "w-32" : "w-16")}>
        <span className={cx("block h-full rounded-full", BAR[level])} style={{ width: pct }} />
      </span>
      <span className="text-xs tabular-nums text-ink-muted">{pct}</span>
    </span>
  );
}

function SourceLink({ item }: { item: ReviewItem }) {
  const raw = sourceUrl(item);
  const href = safeHttpUrl(raw);
  if (!raw) return <span className="text-ink-faint">No source link</span>;
  if (!href) return <span className="break-all font-mono text-xs text-ink-muted">{raw}</span>;
  return <a href={href} target="_blank" rel="noopener noreferrer" className="break-all text-info underline underline-offset-2 hover:text-ink">{raw}</a>;
}

function Quote({ item }: { item: ReviewItem }) {
  const q = supportingQuote(item);
  if (!q) return <p className="text-sm text-ink-muted">No supporting quote was captured.</p>;
  return (
    <blockquote className="rounded-md border-l-4 border-accent bg-surface-sunken px-3 py-2 text-sm leading-relaxed text-ink">
      {highlightSegments(q, quoteTerms(item)).map((s, i) => s.hit
        ? <mark key={i} className="rounded-sm bg-accent-soft px-0.5 font-semibold text-accent-strong">{s.text}</mark>
        : <span key={i}>{s.text}</span>)}
    </blockquote>
  );
}

function Kbd({ children }: { children: string }) {
  return <kbd className="rounded border border-line-strong bg-surface px-1.5 font-mono text-[11px] text-ink">{children}</kbd>;
}

function ListItem({ item, selected, now, onSelect }: { item: ReviewItem; selected: boolean; now: number; onSelect: () => void }) {
  const p = payloadOf(item);
  const domain = sourceDomain(item);
  return (
    <li>
      <button type="button" onClick={onSelect} aria-current={selected ? "true" : undefined}
        className={cx("block w-full border-l-2 px-4 py-3 text-left transition-colors",
          selected ? "border-accent bg-accent-soft/60" : "border-transparent hover:bg-surface-sunken")}>
        <div className="flex items-center justify-between gap-2">
          <CatalogNo>{p.catalog_number ?? item.id}</CatalogNo>
          <span className="shrink-0 text-xs tabular-nums text-ink-faint" title={item.created_at ?? ""}>{ageLabel(item.created_at ?? "", now)}</span>
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-2">
          <StatusPill status={p.lifecycle_status} />
          {!item.verified && <Badge tone="danger">Failed verification</Badge>}
        </div>
        <div className="mt-2 flex items-center justify-between gap-2">
          <ConfidenceBar value={item.confidence} />
          <span className="min-w-0 truncate text-xs text-ink-muted">{domain ?? "no source"}</span>
        </div>
      </button>
    </li>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-1.5">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{title}</h3>
      {children}
    </section>
  );
}

function Detail({ item, busy, rejectRef, onConfirm, onReject, onBack }: {
  item: ReviewItem; busy: boolean; rejectRef: React.RefObject<HTMLTextAreaElement | null>;
  onConfirm: () => void; onReject: (reason: string) => void; onBack: () => void;
}) {
  const p = payloadOf(item);
  const block = confirmBlock(item);
  const [reason, setReason] = useState("");
  return (
    <article aria-label={`Proposal ${p.catalog_number ?? item.id}`} className="space-y-5 px-4 py-4 md:px-5">
      <Button variant="ghost" onClick={onBack} className="-ml-2 h-10 md:hidden">← Back to queue</Button>
      <header className="space-y-2">
        <Badge tone="accent">{AI_LABEL}</Badge>
        <div>
          <div className="text-lg font-semibold"><CatalogNo><span className="text-lg">{p.catalog_number ?? item.id}</span></CatalogNo></div>
          {p.manufacturer && <p className="text-sm text-ink-muted">{p.manufacturer}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
          <span className="text-ink-muted">Proposed status</span>
          <StatusPill status={p.lifecycle_status} />
          {p.status_date && <span className="text-xs text-ink-muted">since {p.status_date}</span>}
        </div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <span className="text-ink-muted">Confidence</span><ConfidenceBar value={item.confidence} wide />
          {item.model && <span className="text-xs text-ink-faint">model: {item.model}</span>}
        </div>
      </header>

      <Section title="Verification">
        {item.verified ? (
          <Notice tone="success">
            <span className="font-medium">Verified.</span> The quote was found word for word on the page, the catalog number sits next to it, and the status matches.
          </Notice>
        ) : (
          <Notice tone="danger">
            <p className="font-medium">Failed verification. It can only be rejected.</p>
            {!!p.reasons?.length && <ul className="mt-1 list-disc pl-5">{p.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
          </Notice>
        )}
      </Section>

      <Section title="Supporting quote from the source">
        <Quote item={item} />
      </Section>

      <Section title="Source">
        <p className="text-sm"><SourceLink item={item} /></p>
      </Section>

      {!!p.successor_catalog_numbers?.length && (
        <Section title="Successors named by the source">
          <p className="flex flex-wrap gap-2">{p.successor_catalog_numbers.map((s) => <CatalogNo key={s}>{s}</CatalogNo>)}</p>
          <p className="text-xs text-ink-muted">Recorded as &quot;needs migration&quot;. This is not a compatibility verdict; run the replacement check before installing.</p>
        </Section>
      )}

      <section className="space-y-4 border-t border-line pt-4">
        <div className="space-y-1.5">
          <span title={block ?? "Add this lifecycle status, with its source, to the shared catalog"} className="inline-block">
            <Button variant="primary" disabled={busy || !!block} onClick={onConfirm} className="h-10 min-w-32">Confirm</Button>
          </span>
          {block
            ? <p className="text-xs text-ink-muted">{block}</p>
            : <p className="text-xs text-ink-muted">Adds this status and its source to the catalog. It does not change anything in the plant.</p>}
        </div>
        <form className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); if (reason.trim()) onReject(reason.trim()); }}>
          <label htmlFor="reject-reason" className="block text-xs font-medium text-ink">Reason for rejecting (required)</label>
          <textarea id="reject-reason" ref={rejectRef} value={reason} maxLength={1000} rows={2}
            onChange={(e) => setReason(e.target.value)} placeholder="Quote does not match the catalog number"
            className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none" />
          <Button type="submit" variant="danger" disabled={busy || !reason.trim()} className="h-10">Reject</Button>
        </form>
      </section>
    </article>
  );
}

function QueueSkeleton() {
  return (
    <div role="status" aria-label="Loading review queue" className="grid gap-4 md:grid-cols-[minmax(300px,380px)_1fr]">
      <Card className="divide-y divide-line">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className="space-y-2 px-4 py-3"><Skeleton className="h-4 w-1/2" /><Skeleton className="h-4 w-1/3" /><Skeleton className="h-2 w-full" /></div>
        ))}
      </Card>
      <Card className="hidden space-y-3 px-5 py-4 md:block">
        <Skeleton className="h-5 w-1/3" /><Skeleton className="h-4 w-1/4" /><Skeleton className="h-16 w-full" /><Skeleton className="h-4 w-1/2" />
      </Card>
      <span className="sr-only">Loading review queue…</span>
    </div>
  );
}

export function ReviewView() {
  const [items, setItems] = useState<ReviewItem[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [now, setNow] = useState(0);
  const rejectRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    let live = true;
    listPending().then((p) => { if (live) { setNow(Date.now()); setItems(p.items); setCursor(p.next_cursor ?? null); } }, (e) => { if (live) setLoadError(e); });
    return () => { live = false; };
  }, []);

  async function loadMore() {
    if (!cursor) return;
    try {
      const p = await listPending(cursor);
      setItems((cur) => [...(cur ?? []), ...p.items.filter((x) => !cur?.some((c) => c.id === x.id))]);
      setCursor(p.next_cursor ?? null);
    } catch (e) { setLoadError(e); }
  }

  const selected = items?.find((x) => x.id === selectedId) ?? items?.[0] ?? null;
  const label = (x: ReviewItem) => `${payloadOf(x).catalog_number ?? x.id}`;

  /** Remove the item now and move to the next one; put it back if the server says no. */
  async function decide(item: ReviewItem, action: () => Promise<unknown>, done: string) {
    if (!items) return;
    const { next, rollback } = removeOptimistic(items, item.id);
    setItems(next); setSelectedId(nextAfterRemoval(items.map((x) => x.id), item.id)); setMobileOpen(false);
    setBusyId(item.id); setActionError(null); setNotice(null);
    try {
      await action();
      setNotice(done);
    } catch (e) {
      setItems((cur) => rollback(cur ?? []));
      setSelectedId(item.id);
      setActionError(e);
    } finally {
      setBusyId(null);
    }
  }

  const confirm = (x: ReviewItem) => decide(x, () => confirmProposal(x.id), `Confirmed ${label(x)}. Added to the catalog with its source.`);
  const reject = (x: ReviewItem, reason: string) => decide(x, () => rejectProposal(x.id, reason), `Rejected ${label(x)}.`);

  // Keyboard: j/k move, c confirm, r jump to the reject reason. Read the latest state through a ref.
  const onKey = useRef<(e: KeyboardEvent) => void>(() => {});
  useEffect(() => {
    onKey.current = (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey || !items?.length) return;
      if (isTypingTarget(e.target as HTMLElement | null) || document.querySelector("dialog[open]")) return;
      const ids = items.map((x) => x.id);
      const key = e.key.toLowerCase();
      if (key === "j" || key === "k") {
        e.preventDefault();
        setSelectedId(moveSelection(ids, selected?.id ?? null, key === "j" ? 1 : -1));
      } else if (key === "c" && selected && !confirmBlock(selected) && busyId !== selected.id) {
        e.preventDefault();
        void confirm(selected);
      } else if (key === "r" && selected) {
        e.preventDefault();
        setMobileOpen(true);
        requestAnimationFrame(() => rejectRef.current?.focus());
      }
    };
  });
  useEffect(() => {
    const h = (e: KeyboardEvent) => onKey.current(e);
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  useEffect(() => {
    if (!mobileOpen) return;
    const h = (e: KeyboardEvent) => { if (e.key === "Escape") setMobileOpen(false); };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [mobileOpen]);

  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader title="Review queue"
        description="Lifecycle facts the research assistant found on vendor pages. Nothing reaches the catalog until a person confirms it."
        actions={items && items.length > 0 ? <Badge tone="neutral"><span className="tabular-nums">{items.length}</span>&nbsp;waiting</Badge> : undefined} />
      {notice && <Notice tone="success">{notice}</Notice>}
      {actionError != null && <ErrorNotice error={actionError} />}
      {loadError != null ? <ErrorNotice error={loadError} /> : !items ? <QueueSkeleton /> : items.length === 0 ? (
        <EmptyState title="Nothing to review"
          body={<>When lifecycle research reads a vendor page, each finding (for example &quot;1756-L61 is discontinued&quot;) lands here with the page link and the exact quote it relied on. Confirm it to record the status in the catalog, or reject it with a reason. AI only proposes; a person decides.</>} />
      ) : (
        <div className="grid items-start gap-4 md:grid-cols-[minmax(300px,380px)_1fr]">
          <div className="space-y-2">
            <Card className="overflow-hidden">
              <div className="flex items-center justify-between border-b border-line px-4 py-2">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Proposals</h2>
                <span className="text-xs tabular-nums text-ink-faint">{items.length}</span>
              </div>
              <ul className="divide-y divide-line" aria-label="Proposals waiting for review">
                {items.map((x) => (
                  <ListItem key={x.id} item={x} now={now} selected={x.id === selected?.id}
                    onSelect={() => { setSelectedId(x.id); setMobileOpen(true); }} />
                ))}
              </ul>
              {cursor && <div className="border-t border-line px-4 py-2"><Button size="sm" onClick={loadMore}>Load more</Button></div>}
            </Card>
            <p className="hidden items-center gap-1.5 px-1 text-xs text-ink-muted md:flex" aria-label="Keyboard shortcuts">
              <Kbd>j</Kbd><Kbd>k</Kbd> move <span aria-hidden>·</span> <Kbd>c</Kbd> confirm <span aria-hidden>·</span> <Kbd>r</Kbd> reject
            </p>
          </div>
          {selected && (
            <Card className={cx("md:sticky md:top-4 md:block",
              mobileOpen ? "fixed inset-0 z-40 overflow-y-auto rounded-none border-0 md:static md:rounded-lg md:border" : "hidden")}>
              <Detail key={selected.id} item={selected} busy={busyId === selected.id} rejectRef={rejectRef}
                onBack={() => setMobileOpen(false)} onConfirm={() => confirm(selected)} onReject={(r) => reject(selected, r)} />
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
