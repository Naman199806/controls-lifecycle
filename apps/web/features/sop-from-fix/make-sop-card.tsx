"use client";
/**
 * MakeSopCard (brief 158): "Make this an SOP" on Line main. Lists the faults a fixed rule found fixed the same way
 * at least 3 times in 6 months with no SOP yet (one machine's entry, or the whole line), with the fixes it rests on.
 * One click asks the API for a draft: the machine's LOTO procedure first, every step citing a fix. It opens in the
 * SOP editor as a draft; an engineer edits and approves it before it is live. Four states: loading, empty (renders
 * nothing on Line main unless `showEmpty`), error, data.
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PartChip } from "@/components/parts/part-chip";
import { Badge, Button, Card, CardHeader, EmptyState, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { draftFromFix, lineCandidates, machineCandidates } from "./api";
import { agoLabel, candidateKey, draftedLine, fixLabel, forMachine, typicalLabel } from "./logic";
import type { Candidate, CandidateList, DraftOut } from "./types";

function CandidateRow({ c, showMachine, onDrafted }: { c: Candidate; showMachine: boolean; onDrafted: (d: DraftOut & { offline?: string }) => void }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const typical = typicalLabel(c.median_minutes);
  const listId = `fixes-${candidateKey(c).replace(/[^a-zA-Z0-9-]/g, "-")}`;
  return (
    <li className="space-y-2 px-4 py-3" aria-label={`${c.machine_name ?? "Machine"} fault ${c.fault_code}`}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 space-y-1">
          <p className="flex flex-wrap items-center gap-1.5">
            <Badge tone="accent">Fault {c.fault_code}</Badge>
            {showMachine && c.machine_name && <span className="text-sm font-medium text-ink">{c.machine_name}</span>}
            {c.has_loto ? <Badge tone="success">LOTO procedure on file</Badge> : <Badge tone="danger">No LOTO procedure</Badge>}
          </p>
          <p className="text-sm text-ink">
            Fixed {c.count} times {c.way === "part" ? <>with part <PartChip catalog={c.way_value} noReserve /></> : "the same way (confirmed summary)"}
            {" "}in 6 months
          </p>
          <p className="text-xs text-ink-muted">
            Last {agoLabel(c.last_at)}{typical ? ` · ${typical}` : ""} · no SOP for this fault yet
          </p>
        </div>
        <div className="flex shrink-0 flex-col gap-1.5 sm:items-end">
          <Button variant="primary" size="sm" className="h-10 sm:h-8" disabled={busy} onClick={async () => {
            setBusy(true); setErr(null);
            try { onDrafted(await draftFromFix(c)); } catch (e) { setErr(e); } finally { setBusy(false); }
          }}>{busy ? "Drafting…" : "Make this an SOP"}</Button>
          <button type="button" className="inline-flex h-10 items-center text-xs font-medium text-accent-strong hover:underline focus-visible:outline-2 focus-visible:outline-accent sm:h-auto"
            aria-expanded={open} aria-controls={listId} onClick={() => setOpen((v) => !v)}>
            {open ? "Hide the fixes" : `The ${c.count} fixes it cites`}
          </button>
        </div>
      </div>
      {open && (
        <ol id={listId} className="space-y-1 rounded-md bg-surface-sunken px-3 py-2" aria-label="Fixes the draft will cite">
          {c.fixes.map((f) => (
            <li key={f.id} className="flex flex-col text-xs sm:flex-row sm:items-center sm:gap-2">
              {f.href ? <Link className="font-medium text-ink hover:underline" href={f.href}>{f.title}</Link>
                : <span className="font-medium text-ink">{f.title}</span>}
              <span className="text-ink-muted">{fixLabel(f)}</span>
            </li>
          ))}
        </ol>
      )}
      {err != null && <ErrorNotice error={err} />}
    </li>
  );
}

export function MakeSopCard({ lineId, machineId, showEmpty = false }: { lineId: string; machineId?: string | null; showEmpty?: boolean }) {
  const router = useRouter();
  const got = useLoad<CandidateList>(() => (machineId ? machineCandidates(machineId) : lineCandidates(lineId)), [lineId, machineId]);
  const [done, setDone] = useState<(DraftOut & { offline?: string }) | null>(null);
  const items = got.data ? forMachine(got.data.items, machineId) : [];
  if (got.data && items.length === 0 && !showEmpty && !done) return null;
  return (
    <Card aria-label="Make this an SOP">
      <CardHeader title="Proven fixes ready to become SOPs"
        subtitle="Found by a fixed rule: the same fix on the same machine and fault at least 3 times in 6 months, and no SOP yet"
        actions={<Badge tone="info">Rule verdict</Badge>} />
      {done ? (
        <div role="status" className="mx-4 mb-3 space-y-1 rounded-md bg-success-soft px-3 py-2 text-sm text-success">
          <p>{done.offline ?? draftedLine(done)}</p>
          {!done.offline && done.message && <p className="text-xs">{done.message}</p>}
          <Link className="font-medium underline" href={done.href}>Open the draft</Link>
        </div>
      ) : null}
      {got.error != null ? <div className="px-4 pb-3"><ErrorNotice error={got.error} /></div>
        : !got.data ? (
          <div className="space-y-2 px-4 pb-3" aria-busy="true"><Skeleton className="h-5 w-2/3" /><Skeleton className="h-5 w-1/2" /></div>
        ) : items.length === 0 ? (
          <EmptyState title="No proven fix waiting for an SOP"
            body="When the same fix works 3 times in 6 months on one machine and fault, it shows here to become an SOP." />
        ) : (
          <ul className="divide-y divide-line" aria-label="Proven fixes">
            {items.map((c) => (
              <CandidateRow key={candidateKey(c)} c={c} showMachine={!machineId}
                onDrafted={(d) => { setDone(d); if (!d.offline) router.push(d.href); }} />
            ))}
          </ul>
        )}
      {got.data && items.length > 0 && (
        <p className="border-t border-line px-4 py-2 text-xs text-ink-faint">
          AI drafts the wording only: every step cites one of these fixes, the machine&apos;s LOTO procedure comes first,
          and an engineer edits and approves it before it is live. Source: {got.data.rule_id}.
        </p>
      )}
    </Card>
  );
}
