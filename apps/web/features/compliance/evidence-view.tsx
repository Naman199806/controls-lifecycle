"use client";
/** Per-line quality evidence (brief 101): 8D/3D reports, SOP approvals, PFMEA versions and training sign-offs mapped to
 *  IATF 16949 / ISO 9001 clauses by a fixed table. Auditors decide conformity; this shows where the records are. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Stat, Td, Th } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { exportEvidenceZip, getEvidence } from "./api";
import { EVIDENCE_KIND, coverageGaps, evidenceCounts, fmtTime, sourceNote } from "./logic";
import type { ClauseCoverage, EvidenceItem } from "./types";

function ClauseTable({ rows }: { rows: ClauseCoverage[] }) {
  return (
    <>
      <ul className="space-y-2 md:hidden">
        {rows.map((c) => (
          <li key={c.standard + c.clause} className="flex items-start justify-between gap-2 rounded-md border border-line px-3 py-2 text-sm">
            <span className="min-w-0"><span className="font-mono text-xs text-ink-muted">{c.standard.split(":")[0]} {c.clause}</span><span className="block">{c.title}</span></span>
            {c.records > 0 ? <Badge tone="success">{c.records} record{c.records === 1 ? "" : "s"}</Badge> : <Badge tone="danger">No evidence</Badge>}
          </li>
        ))}
      </ul>
      <div className="hidden overflow-hidden rounded-lg border border-line md:block">
        <table className="w-full border-collapse text-sm">
          <thead><tr><Th>Standard</Th><Th>Clause</Th><Th>Title</Th><Th className="text-right">Approved records</Th></tr></thead>
          <tbody>{rows.map((c) => (
            <tr key={c.standard + c.clause} className="last:[&>td]:border-b-0">
              <Td className="whitespace-nowrap text-ink-muted">{c.standard}</Td>
              <Td className="font-mono text-xs">{c.clause}</Td>
              <Td>{c.title}</Td>
              <Td className="text-right">{c.records > 0 ? <span className="tabular-nums">{c.records}</span> : <Badge tone="danger">No evidence</Badge>}</Td>
            </tr>))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function ItemRow({ it }: { it: EvidenceItem }) {
  return (
    <li className="flex flex-col gap-1 py-3 sm:flex-row sm:items-start sm:gap-4">
      <div className="sm:w-44"><Badge tone={it.approved ? "success" : "neutral"}>{it.approved ? "✓ Approved" : `○ ${it.status.replace(/_/g, " ")}`}</Badge></div>
      <div className="min-w-0 flex-1">
        <p className="font-medium text-ink">{it.title}{it.version != null && <span className="ml-1 text-xs font-normal text-ink-muted">v{it.version}</span>}</p>
        <p className="text-xs text-ink-muted">{EVIDENCE_KIND[it.kind]} · {it.clauses.map((c) => `${c.standard.startsWith("IATF") ? "IATF" : "ISO"} ${c.clause}`).join(", ")}</p>
      </div>
      <p className="text-xs tabular-nums text-ink-muted">{it.approved_at ? `Approved ${fmtTime(it.approved_at)}` : "Not approved yet"}</p>
    </li>
  );
}

export function EvidenceView({ lineId }: { lineId: string }) {
  const ev = useLoad(() => getEvidence(lineId), [lineId]);
  const [busy, setBusy] = useState(false);
  const [dlError, setDlError] = useState<unknown>(null);
  const [done, setDone] = useState<string | null>(null);
  if (ev.error != null) return <ErrorNotice error={ev.error} />;
  if (!ev.data) return <ListSkeleton rows={6} label="Loading evidence" />;
  const d = ev.data;
  const counts = evidenceCounts(d);
  const gaps = coverageGaps(d);
  const missing = d.sources.filter((s) => sourceNote(s.state));
  const iatf = d.coverage.filter((c) => c.standard.startsWith("IATF"));
  const iso = d.coverage.filter((c) => c.standard.startsWith("ISO"));

  async function download() {
    setBusy(true); setDlError(null); setDone(null);
    try { setDone(await exportEvidenceZip(lineId)); } catch (e) { setDlError(e); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Approved records" value={counts.approved} />
        <Stat label="Waiting for approval" value={counts.pending} />
        <Stat label="Clauses with evidence" value={`${d.coverage.length - gaps.length} / ${d.coverage.length}`} />
        <Stat label="Clauses without evidence" value={gaps.length} tone={gaps.length ? "danger" : undefined} />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" onClick={download} disabled={busy}>{busy ? "Preparing…" : "Download evidence pack (zip)"}</Button>
        <span className="text-xs text-ink-muted">index.csv, clauses.csv, evidence.json and this line&apos;s audit trail for an auditor.</span>
      </div>
      {done && <Notice tone="success">Downloaded {done}.</Notice>}
      {dlError != null && <ErrorNotice error={dlError} />}
      {missing.length > 0 && (
        <Notice tone="info">
          {missing.map((s) => `${EVIDENCE_KIND[s.kind as EvidenceItem["kind"]] ?? s.kind}: ${sourceNote(s.state)}`).join(" · ")}.
          Those clauses show no evidence until the module is in use.
        </Notice>
      )}
      <Card>
        <CardHeader title="Records" subtitle="Only approved records count as evidence. Drafts are listed so gaps are visible." />
        <div className="px-4">
          {d.items.length === 0
            ? <div className="py-3"><EmptyState title="No quality records on this line yet" body="Approve an 8D or 3D report from an incident, an SOP, or a PFMEA version and it appears here, mapped to its clauses." /></div>
            : <ul className="divide-y divide-line">{d.items.map((it) => <ItemRow key={it.kind + it.id} it={it} />)}</ul>}
        </div>
      </Card>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card><CardHeader title="IATF 16949:2016" subtitle="Clause titles as published. The mapping is a fixed table, not AI." /><div className="px-4 py-3"><ClauseTable rows={iatf} /></div></Card>
        <Card><CardHeader title="ISO 9001:2015" /><div className="px-4 py-3"><ClauseTable rows={iso} /></div></Card>
      </div>
    </div>
  );
}
