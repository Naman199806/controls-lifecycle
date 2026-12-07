"use client";
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Loading } from "@/components/ui/states";
import type { ReviewItem } from "@/lib/types";
import { confirmProposal, listPending, rejectProposal } from "./api";
import { confidenceLabel, confirmBlock, highlightSegments, payloadOf, quoteTerms, removeOptimistic, safeHttpUrl, sourceUrl, supportingQuote } from "./logic";

const LEVEL_CLASS = { high: "bg-emerald-100 text-emerald-800", medium: "bg-amber-100 text-amber-800", low: "bg-red-100 text-red-800" };

function Confidence({ value }: { value: number }) {
  const { pct, level } = confidenceLabel(value);
  return <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${LEVEL_CLASS[level]}`} title={`Model confidence (${level})`}>{pct}</span>;
}

function Verification({ item }: { item: ReviewItem }) {
  return item.verified
    ? <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-xs text-emerald-800" title="Passed deterministic checks: quote found verbatim on the page, catalog number near it, status consistent">Verified</span>
    : <span className="rounded bg-red-100 px-1.5 py-0.5 text-xs text-red-800" title={confirmBlock(item) ?? ""}>Unverified</span>;
}

function SourceLink({ item, full = false }: { item: ReviewItem; full?: boolean }) {
  const raw = sourceUrl(item);
  const href = safeHttpUrl(raw);
  if (!raw) return <span className="text-slate-400">no source</span>;
  if (!href) return <span className="break-all font-mono text-xs">{raw}</span>;
  return <a href={href} target="_blank" rel="noopener noreferrer" className="break-all text-sky-800 underline">{full ? raw : new URL(href).hostname}</a>;
}

function Quote({ item }: { item: ReviewItem }) {
  const q = supportingQuote(item);
  if (!q) return <p className="text-slate-500">No supporting quote.</p>;
  return (
    <blockquote className="border-l-4 border-amber-400 bg-amber-50 px-3 py-2 italic">
      {highlightSegments(q, quoteTerms(item)).map((s, i) => s.hit ? <mark key={i} className="bg-amber-300 not-italic font-medium">{s.text}</mark> : <span key={i}>{s.text}</span>)}
    </blockquote>
  );
}

function Drawer({ item, busy, onClose, onConfirm, onReject }: {
  item: ReviewItem; busy: boolean; onClose: () => void; onConfirm: () => void; onReject: (reason: string) => void;
}) {
  const p = payloadOf(item);
  const block = confirmBlock(item);
  const [reason, setReason] = useState("");
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/30" onClick={onClose}>
      <aside role="dialog" aria-modal="true" aria-label={`Proposal ${p.catalog_number ?? item.id}`}
        className="h-full w-full max-w-xl space-y-3 overflow-y-auto bg-white p-4 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between">
          <div>
            <h2 className="text-base font-semibold">{p.manufacturer} <span className="font-mono">{p.catalog_number}</span></h2>
            <p className="text-slate-600">Proposed status: <strong>{p.lifecycle_status?.replace(/_/g, " ") ?? "unknown"}</strong>{p.status_date ? ` (since ${p.status_date})` : ""}</p>
          </div>
          <button type="button" onClick={onClose} className="px-2 text-lg" aria-label="Close">×</button>
        </div>
        <div className="flex flex-wrap items-center gap-2"><Confidence value={item.confidence} /><Verification item={item} />{item.model && <span className="text-xs text-slate-500">model: {item.model}</span>}</div>
        <section><h3 className="mb-1 text-xs font-semibold uppercase text-slate-500">Supporting quote</h3><Quote item={item} /></section>
        <section><h3 className="mb-1 text-xs font-semibold uppercase text-slate-500">Source</h3>
          <SourceLink item={item} full />
        </section>
        {!!p.successor_catalog_numbers?.length && (
          <section><h3 className="mb-1 text-xs font-semibold uppercase text-slate-500">Successors named by the source</h3>
            <p className="font-mono">{p.successor_catalog_numbers.join(", ")}</p>
            <p className="text-xs text-slate-500">Recorded as &quot;needs migration&quot;. This is not a compatibility verdict; run the replacement check before installing.</p>
          </section>
        )}
        {!item.verified && !!p.reasons?.length && (
          <section><h3 className="mb-1 text-xs font-semibold uppercase text-slate-500">Why it failed verification</h3>
            <ul className="list-disc pl-5 text-red-800">{p.reasons.map((r) => <li key={r}>{r}</li>)}</ul>
          </section>
        )}
        <section className="space-y-2 border-t border-slate-200 pt-3">
          <span title={block ?? "Add this lifecycle status, with its source, to the shared catalog"} className="inline-block">
            <button type="button" disabled={busy || !!block} onClick={onConfirm} className="bg-emerald-700 px-3 py-1 text-white disabled:cursor-not-allowed disabled:opacity-50">Confirm</button>
          </span>
          {block && <p className="text-xs text-slate-600">{block}</p>}
          <form className="flex flex-col gap-1" onSubmit={(e) => { e.preventDefault(); if (reason.trim()) onReject(reason.trim()); }}>
            <label htmlFor="reject-reason" className="text-xs text-slate-600">Reason for rejecting (required)</label>
            <textarea id="reject-reason" value={reason} maxLength={1000} onChange={(e) => setReason(e.target.value)} rows={2} className="border border-slate-400 px-2 py-1" placeholder="Quote does not match the catalog number" />
            <button type="submit" disabled={busy || !reason.trim()} className="self-start bg-red-700 px-3 py-1 text-white disabled:cursor-not-allowed disabled:opacity-50">Reject</button>
          </form>
        </section>
      </aside>
    </div>
  );
}

export function ReviewView() {
  const [items, setItems] = useState<ReviewItem[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    listPending().then((p) => { if (live) { setItems(p.items); setCursor(p.next_cursor ?? null); } }, (e) => { if (live) setLoadError(e); });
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

  /** Remove the row now; put it back if the server says no. */
  async function decide(item: ReviewItem, action: () => Promise<unknown>, done: string) {
    if (!items) return;
    const { next, rollback } = removeOptimistic(items, item.id);
    setItems(next); setOpenId(null); setBusyId(item.id); setActionError(null); setNotice(null);
    try {
      await action();
      setNotice(done);
    } catch (e) {
      setItems((cur) => rollback(cur ?? []));
      setActionError(e);
    } finally {
      setBusyId(null);
    }
  }

  const open = items?.find((x) => x.id === openId) ?? null;
  const label = (x: ReviewItem) => `${payloadOf(x).catalog_number ?? x.id}`;

  return (
    <div className="space-y-3">
      <div>
        <h1 className="text-lg font-semibold">Review queue</h1>
        <p className="text-slate-600">Lifecycle facts the research assistant found on vendor pages. Nothing reaches the catalog until a person confirms it.</p>
      </div>
      {notice && <p role="status" className="border border-emerald-300 bg-emerald-50 p-2 text-emerald-800">{notice}</p>}
      {actionError != null && <ErrorNotice error={actionError} />}
      {loadError != null ? <ErrorNotice error={loadError} /> : !items ? <Loading /> : items.length === 0 ? (
        <div className="border border-dashed border-slate-300 bg-white p-6 text-center text-slate-600">
          <p className="font-medium">Nothing to review.</p>
          <p className="mx-auto mt-1 max-w-xl">When lifecycle research reads a vendor page, each finding (for example &quot;1756-L61 is discontinued&quot;) lands here with the page link and the exact quote it relied on. Confirm it to record the status in the catalog, or reject it with a reason. AI only proposes; a person decides.</p>
        </div>
      ) : (
        <div className="overflow-x-auto border border-slate-300 bg-white">
          <table className="w-full text-left">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500">
              <tr><th className="px-3 py-2">Part</th><th className="px-3 py-2">Proposed status</th><th className="px-3 py-2">Supporting quote</th><th className="px-3 py-2">Source</th><th className="px-3 py-2">Confidence</th><th className="px-3 py-2">Checks</th><th className="px-3 py-2" /></tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {items.map((x) => {
                const p = payloadOf(x);
                const block = confirmBlock(x);
                return (
                  <tr key={x.id} className="align-top">
                    <td className="px-3 py-2"><div className="font-mono">{p.catalog_number}</div><div className="text-xs text-slate-500">{p.manufacturer}</div></td>
                    <td className="px-3 py-2">{p.lifecycle_status?.replace(/_/g, " ")}</td>
                    <td className="max-w-md px-3 py-2"><Quote item={x} /></td>
                    <td className="px-3 py-2"><SourceLink item={x} /></td>
                    <td className="px-3 py-2"><Confidence value={x.confidence} /></td>
                    <td className="px-3 py-2"><Verification item={x} /></td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <button type="button" onClick={() => setOpenId(x.id)} className="mr-2 border border-slate-400 px-2 py-0.5">Details</button>
                      <span title={block ?? "Confirm this lifecycle status"} className="inline-block">
                        <button type="button" disabled={!!block || busyId === x.id}
                          onClick={() => decide(x, () => confirmProposal(x.id), `Confirmed ${label(x)}. Added to the catalog with its source.`)}
                          className="bg-emerald-700 px-2 py-0.5 text-white disabled:cursor-not-allowed disabled:opacity-50">Confirm</button>
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {cursor && <button type="button" onClick={loadMore} className="m-2 border border-slate-400 px-3 py-1">Load more</button>}
        </div>
      )}
      {open && (
        <Drawer item={open} busy={busyId === open.id} onClose={() => setOpenId(null)}
          onConfirm={() => decide(open, () => confirmProposal(open.id), `Confirmed ${label(open)}. Added to the catalog with its source.`)}
          onReject={(reason) => decide(open, () => rejectProposal(open.id, reason), `Rejected ${label(open)}.`)} />
      )}
    </div>
  );
}
