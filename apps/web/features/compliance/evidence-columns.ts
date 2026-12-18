/** Columns of the evidence tables, value only (no JSX) so sort, filter and CSV are unit-tested. The view adds the cells. */
import type { Column } from "@/components/ui/data-table";
import { EVIDENCE_KIND, fmtTime } from "./logic";
import type { ClauseCoverage, EvidenceItem } from "./types";

export const evidenceState = (it: EvidenceItem) => (it.approved ? "Approved" : it.status.replace(/_/g, " "));
const clauseText = (it: EvidenceItem) => it.clauses.map((c) => `${c.standard.startsWith("IATF") ? "IATF" : "ISO"} ${c.clause}`).join(", ");

export const EVIDENCE_COLUMNS: Column<EvidenceItem>[] = [
  { id: "status", header: "Status", filter: "select", phone: 2, value: evidenceState, sortValue: (it) => (it.approved ? 0 : 1) },
  { id: "record", header: "Record", pinned: true, phone: 1, value: (it) => (it.version != null ? `${it.title} v${it.version}` : it.title) },
  { id: "kind", header: "Type", filter: "select", value: (it) => EVIDENCE_KIND[it.kind] },
  { id: "clauses", header: "Clauses", value: clauseText },
  { id: "approved", header: "Approved", phone: 3, value: (it) => (it.approved_at ? fmtTime(it.approved_at) : "Not approved yet"), sortValue: (it) => it.approved_at ?? "" },
];

/** "No evidence" is a word, not just red: a clause with zero approved records says so. */
export const clauseEvidence = (c: ClauseCoverage) => (c.records > 0 ? String(c.records) : "No evidence");

export const CLAUSE_COLUMNS: Column<ClauseCoverage>[] = [
  { id: "standard", header: "Standard", filter: "select", value: (c) => c.standard, className: "whitespace-nowrap" },
  { id: "clause", header: "Clause", pinned: true, phone: 1, value: (c) => c.clause },
  { id: "title", header: "Title", phone: 2, value: (c) => c.title },
  { id: "records", header: "Approved records", numeric: true, phone: 3, value: (c) => c.records },
];
