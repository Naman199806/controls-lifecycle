"use client";
/** Per-line quality evidence (brief 101): 8D/3D reports, SOP approvals, PFMEA versions and training sign-offs mapped to
 *  IATF 16949 / ISO 9001 clauses by a fixed table. Auditors decide conformity; this shows where the records are. */
import { useState } from "react";
import { DataTable, type Column } from "@/components/ui/data-table";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Stat } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import { exportEvidenceZip, getEvidence } from "./api";
import { CLAUSE_COLUMNS, EVIDENCE_COLUMNS, evidenceState } from "./evidence-columns";
import { EVIDENCE_KIND, coverageGaps, evidenceCounts, sourceNote } from "./logic";
import type { ClauseCoverage, EvidenceItem } from "./types";

const CLAUSE_CELLS: Record<string, Column<ClauseCoverage>["cell"]> = {
  standard: (c) => <span className="text-ink-muted">{c.standard}</span>,
  clause: (c) => <span className="font-mono text-xs">{c.clause}</span>,
  records: (c) => (c.records > 0 ? <span className="tabular-nums">{c.records}</span> : <Badge tone="danger">No evidence</Badge>),
};
const CLAUSE_TABLE_COLUMNS: Column<ClauseCoverage>[] = CLAUSE_COLUMNS.map((c) => ({ ...c, cell: CLAUSE_CELLS[c.id] }));

function ClauseTable({ rows, tableId, label }: { rows: ClauseCoverage[]; tableId: string; label: string }) {
  return (
    <DataTable<ClauseCoverage> tableId={tableId} label={label} noun={{ one: "clause", many: "clauses" }} columns={CLAUSE_TABLE_COLUMNS}
      rows={rows} rowId={(c) => c.standard + c.clause} rowTestId="clause-row" csvName={tableId} maxHeightClass="max-h-none" savedViews={false} />
  );
}

const EVIDENCE_CELLS: Record<string, Column<EvidenceItem>["cell"]> = {
  status: (it) => <Badge tone={it.approved ? "success" : "neutral"}>{evidenceState(it)}</Badge>,
  record: (it) => <span className="font-medium text-ink">{it.title}{it.version != null && <span className="ml-1 text-xs font-normal text-ink-muted">v{it.version}</span>}</span>,
};
const EVIDENCE_TABLE_COLUMNS: Column<EvidenceItem>[] = EVIDENCE_COLUMNS.map((c) => ({ ...c, cell: EVIDENCE_CELLS[c.id] }));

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
          <div className="py-3">
            <DataTable<EvidenceItem> tableId="evidence-records" label="Evidence records" noun={{ one: "record", many: "records" }} columns={EVIDENCE_TABLE_COLUMNS}
              rows={d.items} rowId={(it) => it.kind + it.id} rowTestId="evidence-row" csvName="evidence-records" maxHeightClass="max-h-none"
              emptyText={{ title: "No quality records on this line yet", body: "Approve an 8D or 3D report from an incident, an SOP, or a PFMEA version and it appears here, mapped to its clauses." }} />
          </div>
        </div>
      </Card>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card><CardHeader title="IATF 16949:2016" subtitle="Clause titles as published. The mapping is a fixed table, not AI." /><div className="px-4 py-3"><ClauseTable rows={iatf} tableId="evidence-iatf" label="IATF 16949 clauses" /></div></Card>
        <Card><CardHeader title="ISO 9001:2015" /><div className="px-4 py-3"><ClauseTable rows={iso} tableId="evidence-iso" label="ISO 9001 clauses" /></div></Card>
      </div>
    </div>
  );
}
