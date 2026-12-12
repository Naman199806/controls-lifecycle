"use client";
/** Line main › one item (brief 121). Large readable text for the floor (phone at 02:00), the revision, who approved
 *  it and why, and its history. A copy is kept on this device so it opens with no network. Anyone can suggest an
 *  edit (it becomes a change request a steward reviews) or copy it into their workspace to rework it. */
import { MakeSopCard } from "@/features/sop-from-fix/make-sop-card";
import { useParams, useRouter } from "next/navigation";
import { Suspense, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { branchFromMain, getMain, suggestEdit } from "./api";
import { KIND_LABEL, OFFLINE_KEY, getOffline, lineDiff, putOffline, readOfflineStore, routingLine, whenLabel } from "./logic";
import { DiffView } from "@/components/ui/diff-view";
import { Body, LineHubFrame, myName } from "./shared";
import type { ChangeRequest, MainItem } from "./types";
import { openCreated } from "@/lib/open-created";

const enc = encodeURIComponent;

function readStore() {
  try { return readOfflineStore<MainItem>(localStorage.getItem(OFFLINE_KEY)); } catch { return []; }
}

/** Load from the API; keep a copy on the device; fall back to that copy when the network is down. */
async function loadWithCopy(id: string): Promise<{ item: MainItem; offline: string | null }> {
  try {
    const item = await getMain(id);
    try { localStorage.setItem(OFFLINE_KEY, JSON.stringify(putOffline(readStore(), id, item, new Date().toISOString()))); } catch { /* full */ }
    return { item, offline: null };
  } catch (e) {
    const copy = getOffline(readStore(), id);
    if (copy) return { item: copy.value, offline: copy.savedAt };
    throw e;
  }
}

function Suggest({ item, onDone }: { item: MainItem; onDone: (cr: ChangeRequest) => void }) {
  const [text, setText] = useState(item.body ?? "");
  const [reason, setReason] = useState("");
  const [name, setName] = useState(myName());
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const diff = lineDiff(item.body, text);
  const changed = diff.some((d) => d.op !== " ");
  return (
    <Card aria-label="Suggest an edit">
      <CardHeader title="Suggest an edit" subtitle="A steward of the line reviews it before line main changes" />
      <div className="space-y-3 px-4 pb-4">
        <Field label="Text"><textarea aria-label="Suggested text" value={text} onChange={(e) => setText(e.target.value)} rows={8}
          className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 font-mono text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent" /></Field>
        {changed && <div className="rounded-md border border-line"><DiffView diff={diff} label="Suggested change" /></div>}
        <Field label="Why"><Input aria-label="Why" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="What happened on the floor" /></Field>
        <Field label="Your name"><Input aria-label="Your name" value={name} onChange={(e) => setName(e.target.value)} /></Field>
        {err != null && <ErrorNotice error={err} />}
        <Button variant="primary" disabled={busy || !changed || !reason.trim() || !name.trim()} onClick={async () => {
          setBusy(true); setErr(null);
          try { onDone(await suggestEdit(item.id, text, reason.trim(), name.trim())); } catch (e) { setErr(e); } finally { setBusy(false); }
        }}>Send for review</Button>
      </div>
    </Card>
  );
}

function ItemBody({ lineId, itemId }: { lineId: string; itemId: string }) {
  const router = useRouter();
  const res = useLoad(() => loadWithCopy(itemId), [itemId]);
  const [suggesting, setSuggesting] = useState(false);
  const [sent, setSent] = useState<ChangeRequest | null>(null);
  const [err, setErr] = useState<unknown>(null);
  if (res.error != null) return <ErrorNotice error={res.error} />;
  if (!res.data) return <SkeletonRows rows={6} label="Loading" />;
  const { item, offline } = res.data;
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="space-y-4">
        {offline && <p role="status" className="rounded-md bg-info-soft px-3 py-2 text-sm text-info">No network: showing the copy saved on this device {whenLabel(offline)}.</p>}
        <Card aria-label={item.title} className="px-4 py-4">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <Badge tone="success">Line main · Rev {item.label}</Badge>
            <Badge>{KIND_LABEL[item.kind]}</Badge>
            {item.machine_name && <Badge>{item.machine_name}</Badge>}
          </div>
          <h2 className="mb-3 text-lg font-semibold text-ink">{item.title}</h2>
          <Body text={item.body} />
          <p className="mt-4 text-xs text-ink-muted">Approved by {item.approver_name ?? "—"} · {whenLabel(item.released_at)} · Why: {item.change_note ?? "—"}</p>
        </Card>
        {sent ? (
          <p role="status" className="rounded-md bg-success-soft px-3 py-2 text-sm text-success">
            Sent for review. {routingLine(sent)} <a className="underline" href={`/lines/${enc(lineId)}/hub/changes/${enc(sent.id)}`}>Open the change request</a>
          </p>
        ) : suggesting ? <Suggest item={item} onDone={setSent} /> : null}
        {err != null && <ErrorNotice error={err} />}
        {item.machine_id && <MakeSopCard lineId={lineId} machineId={item.machine_id} />}
      </div>
      <div className="space-y-4">
        <Card className="space-y-2 px-4 py-3">
          <Button variant="primary" className="w-full" onClick={() => setSuggesting(true)} disabled={suggesting || !!sent || !!offline}>Suggest an edit</Button>
          <Button className="w-full" disabled={!!offline} onClick={async () => {
            try { const w = await branchFromMain(item.id); openCreated(`/workspace/items/${enc(w.id)}`); } catch (e) { setErr(e); }
          }}>Copy to my workspace</Button>
          <p className="text-xs text-ink-faint">{item.trust}</p>
        </Card>
        <Card aria-label="History">
          <CardHeader title="History" subtitle="Every released revision, who approved it and why" />
          <ol className="divide-y divide-line">
            {item.history.map((h) => (
              <li key={h.revision_id} className="px-4 py-2.5 text-sm">
                <span className="flex items-center justify-between gap-2">
                  <span className="font-medium text-ink">Rev {h.label}</span>
                  <Badge tone={h.status === "released" ? "success" : "neutral"}>{h.status === "released" ? "Current" : "Superseded"}</Badge>
                </span>
                <span className="block text-xs text-ink-muted">{h.approver_name} · {whenLabel(h.released_at)}</span>
                <span className="block text-xs text-ink-faint">{h.change_note}</span>
              </li>
            ))}
          </ol>
        </Card>
      </div>
    </div>
  );
}

function Inner() {
  const { itemId } = useParams<{ itemId: string }>();
  const [, setTick] = useState(0);
  return (
    <LineHubFrame title="Line main" crumbs={[{ label: "Item" }]} onViewer={() => setTick((t) => t + 1)}
      description="Official content of this line. Saved on this device for when the network is down.">
      {(lineId) => <ItemBody lineId={lineId} itemId={itemId} />}
    </LineHubFrame>
  );
}

export default function MainItemPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
