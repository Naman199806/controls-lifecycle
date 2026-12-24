"use client";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CatalogNo, cx, EmptyState, Input, PageHeader, Skeleton, StatusPill } from "@/components/ui/primitives";
import { SuggestionsChip, SuggestionsInbox } from "@/features/suggestions/suggestions-inbox";
import { Notice } from "@/features/tenants/settings-ui";
import type { ReviewItem } from "@/lib/types";
import { confirmProposal, listPending, rejectProposal } from "./api";
import {
  KIND_FILTERS, KIND_LABEL, ageLabel, assetEvidence, confidenceLabel, confirmBlock, highlightSegments, isTypingTarget, itemSubtitle,
  itemTitle, kindOf, manualEvidence, scanEvidence, moveSelection, nextAfterRemoval, payloadOf, quoteTerms, removeOptimistic, safeHttpUrl,
  sourceDomain, sourceUrl, supportingQuote, type KindFilter, type ReviewKind,
} from "./logic";

const BAR = { high: "bg-success", medium: "bg-accent", low: "bg-danger" } as const;
type Counts = Record<KindFilter, number>;
const NO_COUNTS: Counts = { all: 0, lifecycle: 0, asset: 0, manual_part: 0, fault_code: 0 };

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

function Quote({ text, terms, mono = false, empty }: { text: string | null; terms: string[]; mono?: boolean; empty: string }) {
  if (!text) return <p className="text-sm text-ink-muted">{empty}</p>;
  return (
    <blockquote className={cx("whitespace-pre-wrap break-words rounded-md border-l-4 border-accent bg-surface-sunken px-3 py-2 leading-relaxed text-ink",
      mono ? "font-mono text-xs" : "text-sm")}>
      {highlightSegments(text, terms).map((s, i) => s.hit
        ? <mark key={i} className="rounded-sm bg-accent-soft px-0.5 font-semibold text-accent-strong">{s.text}</mark>
        : <span key={i}>{s.text}</span>)}
    </blockquote>
  );
}

function Kbd({ children }: { children: string }) {
  return <kbd className="rounded border border-line-strong bg-surface px-1.5 font-mono text-xs text-ink">{children}</kbd>;
}

function KindChips({ kind, counts, onChange }: { kind: KindFilter; counts: Counts; onChange: (k: KindFilter) => void }) {
  return (
    <div role="group" aria-label="Filter proposals by kind" className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-1">
      {KIND_FILTERS.map((f) => {
        const on = f.key === kind;
        return (
          <button key={f.key} type="button" aria-pressed={on} onClick={() => onChange(f.key)}
            className={cx("inline-flex h-10 shrink-0 items-center gap-2 rounded-md border px-3 text-sm font-medium transition-colors md:h-8",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
              on ? "border-accent bg-accent-soft text-accent-strong" : "border-line bg-surface text-ink hover:bg-surface-sunken")}>
            {f.label}
            <span className={cx("rounded px-1.5 text-xs tabular-nums", on ? "bg-surface text-accent-strong" : "bg-surface-sunken text-ink-muted")}>
              {counts[f.key]}
            </span>
          </button>
        );
      })}
    </div>
  );
}

function listHint(item: ReviewItem): string {
  switch (kindOf(item)) {
    case "lifecycle": return sourceDomain(item) ?? "no source";
    case "asset": {
      const e = assetEvidence(item);
      return e.row ? `row ${e.row}${e.file ? ` · ${e.file}` : ""}` : "no row on file";
    }
    case "manual_part": {
      const e = manualEvidence(item);
      return e.page ? `manual page ${e.page}` : "no page on file";
    }
    default: return "";
  }
}

function itemCell(item: ReviewItem, onSelect: () => void, selected: boolean) {
  const p = payloadOf(item);
  const kind = kindOf(item);
  const sub = kind === "lifecycle" ? null : itemSubtitle(item);
  return (
    <button type="button" onClick={onSelect} aria-current={selected ? "true" : undefined}
      className="block w-full min-w-[14rem] text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
      <span className="flex min-w-0 items-center gap-2">
        <span className="shrink-0 text-xs font-semibold text-ink-muted">{KIND_LABEL[kind]}</span>
        <span className="truncate"><CatalogNo>{itemTitle(item)}</CatalogNo></span>
      </span>
      <span className="mt-1 flex flex-wrap items-center gap-2">
        {kind === "lifecycle" && <StatusPill status={p.lifecycle_status} />}
        {sub && <span className="min-w-0 truncate text-sm text-ink">{sub}</span>}
        {!item.verified && <Badge tone="danger">Failed verification</Badge>}
        {item.verified && !!item.missing_fields?.length && <Badge tone="info">Needs {item.missing_fields.join(", ")}</Badge>}
        <span className="min-w-0 truncate text-xs text-ink-muted">{listHint(item)}</span>
      </span>
    </button>
  );
}

function reviewColumns(now: number, activeId: string | null, select: (item: ReviewItem) => void): Column<ReviewItem>[] {
  return [
    { id: "item", header: "Proposal", pinned: true, phone: 1, value: (x) => itemTitle(x), searchText: (x) => `${KIND_LABEL[kindOf(x)]} ${itemSubtitle(x) ?? ""} ${listHint(x)}`,
      cell: (x) => itemCell(x, () => select(x), x.id === activeId), card: (x) => `${KIND_LABEL[kindOf(x)]} ${itemTitle(x)}` },
    { id: "kind", header: "Kind", phone: 2, filter: "select", defaultHidden: true, value: (x) => KIND_LABEL[kindOf(x)] },
    { id: "confidence", header: "Confidence", unit: "%", numeric: true, phone: 3, value: (x) => Math.round(x.confidence * 100),
      cell: (x) => <ConfidenceBar value={x.confidence} /> },
    { id: "waiting", header: "Waiting", value: (x) => x.created_at ?? null, sortValue: (x) => x.created_at ?? null, date: true, className: "whitespace-nowrap text-xs text-ink-muted",
      cell: (x) => ageLabel(x.created_at ?? "", now), card: (x) => ageLabel(x.created_at ?? "", now) },
  ];
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-1.5">
      <h3 className="text-xs font-semibold text-ink-muted">{title}</h3>
      {children}
    </section>
  );
}

function Values({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(7rem,auto)_1fr] gap-x-4 gap-y-1.5 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-ink-muted">{k}</dt>
          <dd className="min-w-0 break-words text-ink">{v ?? <span className="text-ink-faint">Not given</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

const VERIFIED_TEXT: Record<ReviewKind, string> = {
  lifecycle: "The quote was found word for word on the page, the catalog number sits next to it, and the status matches.",
  asset: "The register row is on file and the category is in the equipment taxonomy. The values are the AI's reading of that row.",
  manual_part: "The quoted line from the manual names this part number, and the page is on file.",
  fault_code: "The fault code, its manual page and the quoted line are on file.",
  other: "",
};

const CONFIRM_TEXT: Record<ReviewKind, string> = {
  lifecycle: "Adds this status and its source to the catalog. It does not change anything in the plant.",
  asset: "Sets the machine's manufacturer, model and category. Nothing is written back to the CMMS.",
  manual_part: "Adds this part to the machine's spare-parts list. It is not a compatibility verdict.",
  fault_code: "Adds this code to the machine's fault-code library used by troubleshooting.",
  other: "",
};

function Verification({ item }: { item: ReviewItem }) {
  const reasons = item.reasons?.length ? item.reasons : payloadOf(item).reasons ?? [];
  return (
    <Section title="Verification">
      {item.verified ? (
        <Notice tone="success"><span className="font-medium">Checked.</span> {VERIFIED_TEXT[kindOf(item)]}</Notice>
      ) : (
        <Notice tone="danger">
          <p className="font-medium">Failed verification. It can only be rejected.</p>
          {!!reasons.length && <ul className="mt-1 list-disc pl-5">{reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
        </Notice>
      )}
    </Section>
  );
}

function LifecycleEvidence({ item }: { item: ReviewItem }) {
  const p = payloadOf(item);
  return (
    <>
      <Section title="Supporting quote from the source">
        <Quote text={supportingQuote(item)} terms={quoteTerms(item)} empty="No supporting quote was captured." />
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
    </>
  );
}

function AssetEvidence({ item }: { item: ReviewItem }) {
  const p = payloadOf(item);
  const e = assetEvidence(item);
  return (
    <>
      <Section title="Proposed values">
        <Values rows={[["Manufacturer", p.manufacturer], ["Model", p.model ? <CatalogNo>{p.model}</CatalogNo> : null],
          ["Category", p.category ? p.category.replace(/_/g, " ") : null]]} />
      </Section>
      <Section title="Asset register row">
        <p className="text-xs text-ink-muted">{e.file ?? "Imported register"}{e.row ? <> · row <span className="tabular-nums">{e.row}</span></> : null}</p>
        <Quote text={e.text} terms={quoteTerms(item)} mono empty="No row text was kept for this proposal." />
      </Section>
      {(p.notes || !!p.warnings?.length) && (
        <Section title="AI notes">
          {p.notes && <p className="text-sm text-ink">{p.notes}</p>}
          {!!p.warnings?.length && <ul className="list-disc pl-5 text-sm text-ink-muted">{p.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
        </Section>
      )}
    </>
  );
}

function ScanPicture({ item }: { item: ReviewItem }) {
  const scan = scanEvidence(item);
  if (!scan) return null;
  return (
    <Section title="Picture of the place on the scanned page">
      {scan.hardToRead && <p className="text-sm text-danger">Hard to read. Compare every character with the picture.</p>}
      {scan.picture
        // eslint-disable-next-line @next/next/no-img-element -- a data: URL; nothing for next/image to resize
        ? <img src={scan.picture} alt="The line of the scanned page this was read from" className="max-w-full rounded-md border border-line" />
        : <p className="text-sm text-ink-muted">No picture was kept.</p>}
    </Section>
  );
}

function ManualEvidence({ item }: { item: ReviewItem }) {
  const p = payloadOf(item);
  const e = manualEvidence(item);
  return (
    <>
      <ScanPicture item={item} />
      <Section title="Part row">
        <Values rows={[["Part number", p.part_number ? <CatalogNo>{p.part_number}</CatalogNo> : null], ["Description", p.description],
          ["Quantity", p.quantity != null ? <span className="tabular-nums">{p.quantity}</span> : null], ["Manufacturer", p.manufacturer]]} />
      </Section>
      <Section title="Quoted line from the manual">
        <p className="text-xs text-ink-muted">
          {e.page ? <>Page <span className="tabular-nums">{e.page}</span></> : "Page not on file"}
          {e.line ? <>, line <span className="tabular-nums">{e.line}</span></> : null}
          {e.machineId && <> · <Link href={`/machines/${encodeURIComponent(e.machineId)}/manuals`} className="text-info underline underline-offset-2 hover:text-ink">Open the machine&apos;s manuals</Link></>}
        </p>
        <Quote text={e.quote} terms={quoteTerms(item)} mono empty="No quoted line was kept for this row." />
      </Section>
    </>
  );
}

function Detail({ item, busy, fix, onFix, rejectRef, onConfirm, onReject, onBack }: {
  item: ReviewItem; busy: boolean; fix: string; onFix: (v: string) => void; rejectRef: React.RefObject<HTMLTextAreaElement | null>;
  onConfirm: () => void; onReject: (reason: string) => void; onBack: () => void;
}) {
  const p = payloadOf(item);
  const kind = kindOf(item);
  const block = confirmBlock(item, { manufacturer: fix });
  const [reason, setReason] = useState("");
  const needsManufacturer = item.verified && item.status === "proposed" && !!item.missing_fields?.includes("manufacturer");
  const sub = itemSubtitle(item);
  return (
    <article aria-label={`${KIND_LABEL[kind]} proposal ${itemTitle(item)}`} className="space-y-5 px-4 py-4 md:px-5">
      <Button variant="ghost" onClick={onBack} className="-ml-2 h-10 md:hidden">← Back to queue</Button>
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={item.origin === "rule" ? "info" : "accent"}>{item.label || "AI suggestion · needs review"}</Badge>
          <Badge tone="neutral">{KIND_LABEL[kind]}</Badge>
        </div>
        <div>
          <div className="text-lg font-semibold"><CatalogNo><span className="text-lg">{itemTitle(item)}</span></CatalogNo></div>
          {sub && <p className="text-sm text-ink-muted">{sub}</p>}
        </div>
        {kind === "lifecycle" && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
            <span className="text-ink-muted">Proposed status</span>
            <StatusPill status={p.lifecycle_status} />
            {p.status_date && <span className="text-xs text-ink-muted">since {p.status_date}</span>}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <span className="text-ink-muted">Confidence</span><ConfidenceBar value={item.confidence} wide />
          {item.model && <span className="text-xs text-ink-faint">model: {item.model}</span>}
        </div>
      </header>

      <Verification item={item} />
      {kind === "lifecycle" && <LifecycleEvidence item={item} />}
      {kind === "asset" && <AssetEvidence item={item} />}
      {(kind === "manual_part" || kind === "fault_code") && <ManualEvidence item={item} />}

      <section className="space-y-4 border-t border-line pt-4">
        {needsManufacturer && (
          <div className="space-y-1.5">
            <label htmlFor="confirm-manufacturer" className="block text-xs font-medium text-ink">Manufacturer (required: the source does not name it)</label>
            <Input id="confirm-manufacturer" value={fix} maxLength={120} onChange={(e) => onFix(e.target.value)}
              placeholder="Full vendor name, for example Rockwell Automation" className="w-full md:max-w-sm" />
          </div>
        )}
        <div className="space-y-1.5">
          <span title={block ?? CONFIRM_TEXT[kind]} className="inline-block">
            <Button variant="primary" disabled={busy || !!block} onClick={onConfirm} className="h-10 min-w-32">Confirm</Button>
          </span>
          <p className="text-xs text-ink-muted">{block ?? CONFIRM_TEXT[kind]}</p>
        </div>
        <form className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); if (reason.trim()) onReject(reason.trim()); }}>
          <label htmlFor="reject-reason" className="block text-xs font-medium text-ink">Reason for rejecting (required)</label>
          <textarea id="reject-reason" ref={rejectRef} value={reason} maxLength={1000} rows={2}
            onChange={(e) => setReason(e.target.value)}
            placeholder={kind === "lifecycle" ? "Quote does not match the catalog number" : kind === "asset" ? "Wrong manufacturer for this asset" : "Not a spare part for this machine"}
            className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none" />
          <Button type="submit" variant="danger" disabled={busy || !reason.trim()} className="h-10">Reject</Button>
        </form>
      </section>
    </article>
  );
}

function QueueSkeleton() {
  return (
    <div role="status" aria-label="Loading review queue" className="grid gap-4 lg:grid-cols-[minmax(380px,520px)_minmax(0,1fr)]">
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

const EMPTY: Record<KindFilter, { title: string; body: string }> = {
  all: { title: "Nothing to review", body: "AI suggestions land here with their evidence: lifecycle facts with the vendor page and quote, asset details with the register row, and manual spare parts with the page and line. Confirm one to apply it, or reject it with a reason. AI only proposes; a person decides." },
  lifecycle: { title: "No lifecycle facts to review", body: "When lifecycle research reads a vendor page, each finding (for example \"1756-L61 is discontinued\") lands here with the page link and the exact quote it relied on." },
  asset: { title: "No asset suggestions to review", body: "When an asset register import has rows the fixed rules could not resolve, the AI's reading of each row (manufacturer, model, category) lands here with the row text." },
  manual_part: { title: "No manual parts to review", body: "When an OEM manual is read for a machine, each spare-part row lands here with the page and the quoted line it came from." },
  fault_code: { title: "No fault codes to review", body: "When a manual's alarm or fault table is read, each code lands here with its meaning, the page and the quoted line." },
};

export function ReviewView() {
  const [kind, setKind] = useState<KindFilter>("all");
  // /review?kind=suggestions opens the suggestions inbox (brief 154); a chip click overrides it.
  const inboxFromUrl = useSyncExternalStore(() => () => {},
    () => new URLSearchParams(window.location.search).get("kind") === "suggestions", () => false);
  const [inboxPicked, setInbox] = useState<boolean | null>(null);
  const inbox = inboxPicked ?? inboxFromUrl;
  const [suggestionCount, setSuggestionCount] = useState<number | undefined>(undefined);
  const [items, setItems] = useState<ReviewItem[] | null>(null);
  const [counts, setCounts] = useState<Counts>(NO_COUNTS);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [fix, setFix] = useState<{ id: string; manufacturer: string }>({ id: "", manufacturer: "" });
  const [now, setNow] = useState(0);
  const rejectRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    let live = true;
    listPending(undefined, kind).then((p) => {
      if (!live) return;
      setNow(Date.now()); setItems(p.items); setCursor(p.next_cursor ?? null); setLoadError(null);
      if (p.counts) setCounts({ ...NO_COUNTS, ...p.counts });
    }, (e) => { if (live) setLoadError(e); });
    return () => { live = false; };
  }, [kind]);

  function changeKind(k: KindFilter) {
    setInbox(false);
    if (k === kind) return;
    setItems(null); setSelectedId(null); setMobileOpen(false); setNotice(null); setActionError(null); setKind(k);
  }

  async function loadMore() {
    if (!cursor) return;
    try {
      const p = await listPending(cursor, kind);
      setItems((cur) => [...(cur ?? []), ...p.items.filter((x) => !cur?.some((c) => c.id === x.id))]);
      setCursor(p.next_cursor ?? null);
    } catch (e) { setLoadError(e); }
  }

  const selected = items?.find((x) => x.id === selectedId) ?? items?.[0] ?? null;
  const columns = useMemo(() => reviewColumns(now, selected?.id ?? null, (x) => { setSelectedId(x.id); setMobileOpen(true); }), [now, selected?.id]);
  const manufacturer = selected && fix.id === selected.id ? fix.manufacturer : "";

  /** Remove the item now and move to the next one; put it back if the server says no. */
  async function decide(item: ReviewItem, action: () => Promise<unknown>, done: string) {
    if (!items) return;
    const { next, rollback } = removeOptimistic(items, item.id);
    setItems(next); setSelectedId(nextAfterRemoval(items.map((x) => x.id), item.id)); setMobileOpen(false);
    setBusyId(item.id); setActionError(null); setNotice(null);
    try {
      await action();
      const k = kindOf(item);
      setCounts((c) => ({ ...c, all: Math.max(0, c.all - 1), ...(k !== "other" ? { [k]: Math.max(0, c[k] - 1) } : {}) }));
      setNotice(done);
    } catch (e) {
      setItems((cur) => rollback(cur ?? []));
      setSelectedId(item.id);
      setActionError(e);
    } finally {
      setBusyId(null);
    }
  }

  const DONE: Record<ReviewKind, string> = {
    lifecycle: "Added to the catalog with its source.",
    asset: "Applied to the machine.",
    manual_part: "Added to the machine's spare-parts list.",
    fault_code: "Added to the machine's fault-code library.",
    other: "",
  };
  const confirm = (x: ReviewItem, m: string) =>
    decide(x, () => confirmProposal(x.id, { manufacturer: m }), `Confirmed ${itemTitle(x)}. ${DONE[kindOf(x)]}`);
  const reject = (x: ReviewItem, reason: string) => decide(x, () => rejectProposal(x.id, reason), `Rejected ${itemTitle(x)}.`);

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
      } else if (key === "c" && selected && !confirmBlock(selected, { manufacturer }) && busyId !== selected.id) {
        e.preventDefault();
        void confirm(selected, manufacturer);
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
        description="Suggestions waiting for a person: lifecycle facts from vendor pages, asset details from register imports, and spare parts read from manuals. Nothing is applied until someone confirms it."
        actions={counts.all > 0 ? <Badge tone="neutral"><span className="tabular-nums">{counts.all}</span>&nbsp;waiting</Badge> : undefined} />
      <div className="flex flex-wrap items-start gap-2">
        <KindChips kind={inbox ? ("" as KindFilter) : kind} counts={counts} onChange={changeKind} />
        <SuggestionsChip on={inbox} count={suggestionCount} onSelect={() => setInbox(true)} />
      </div>
      {inbox ? <SuggestionsInbox onCounts={(c) => setSuggestionCount(c.all)} /> : <>
      {notice && <Notice tone="success">{notice}</Notice>}
      {actionError != null && <ErrorNotice error={actionError} />}
      {loadError != null ? <ErrorNotice error={loadError} /> : !items ? <QueueSkeleton /> : items.length === 0 ? (
        <EmptyState title={EMPTY[kind].title} body={EMPTY[kind].body}
          action={kind !== "all" && counts.all > 0 ? <Button onClick={() => changeKind("all")}>Show all kinds</Button> : undefined} />
      ) : (
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(300px,380px)_minmax(0,1fr)]">
          <div className="min-w-0 space-y-2">
            <Card className="overflow-hidden">
              <div className="flex items-center justify-between border-b border-line px-4 py-2">
                <h2 className="text-xs font-semibold text-ink-muted">Proposals</h2>
                <span className="text-xs tabular-nums text-ink-faint">{items.length}</span>
              </div>
              <div className="p-3">
                <DataTable<ReviewItem> tableId="review-queue" label="Proposals waiting for review" noun={{ one: "proposal", many: "proposals" }}
                  columns={columns} rows={items} rowId={(x) => x.id} activeId={selected?.id ?? null} jkKeys={false}
                  onRowOpen={(x) => { setSelectedId(x.id); setMobileOpen(true); }} csvName="review-queue" maxHeightClass="max-h-[65vh]" />
              </div>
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
                fix={manufacturer} onFix={(v) => setFix({ id: selected.id, manufacturer: v })}
                onBack={() => setMobileOpen(false)} onConfirm={() => confirm(selected, manufacturer)} onReject={(r) => reject(selected, r)} />
            </Card>
          )}
        </div>
      )}
      </>}
    </div>
  );
}
