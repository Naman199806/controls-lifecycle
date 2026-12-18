import { test } from "node:test";
import assert from "node:assert/strict";
import { filterRows, sortRows, toCsv } from "../../components/ui/data-table/logic";
import { CLAUSE_COLUMNS, EVIDENCE_COLUMNS } from "./evidence-columns";
import type { ClauseCoverage, EvidenceItem } from "./types";

const item = (id: string, o: Partial<EvidenceItem>) => ({ id, kind: "sop", title: `SOP ${id}`, version: null, status: "approved", approved: true,
  approved_at: "2026-12-01T10:00:00Z", clauses: [{ standard: "IATF 16949:2016", clause: "8.5.1" }], ...o }) as unknown as EvidenceItem;
const items = [item("a", {}), item("b", { approved: false, status: "in_review", approved_at: null, kind: "pfmea", version: 3 })];
const clauses = [
  { standard: "IATF 16949:2016", clause: "8.5.1", title: "Control of production", records: 2 },
  { standard: "ISO 9001:2015", clause: "7.2", title: "Competence", records: 0 },
] as ClauseCoverage[];

test("evidence records sort by approval and filter by status", () => {
  assert.deepEqual(sortRows(items, EVIDENCE_COLUMNS, { id: "status", dir: "asc" }).map((i) => i.id), ["a", "b"]);
  assert.deepEqual(filterRows(items, EVIDENCE_COLUMNS, "", { status: "in review" }).map((i) => i.id), ["b"]);
});

test("evidence CSV shows version, words for status and the clause list", () => {
  const csv = toCsv(items, EVIDENCE_COLUMNS).split("\r\n");
  assert.equal(csv[0], "Status,Record,Type,Clauses,Approved");
  assert.equal(csv[2], "in review,SOP b v3,PFMEA version,IATF 8.5.1,Not approved yet");
});

test("clauses sort by records and filter by standard", () => {
  assert.deepEqual(sortRows(clauses, CLAUSE_COLUMNS, { id: "records", dir: "desc" }).map((c) => c.clause), ["8.5.1", "7.2"]);
  assert.deepEqual(filterRows(clauses, CLAUSE_COLUMNS, "", { standard: "ISO 9001:2015" }).map((c) => c.clause), ["7.2"]);
  assert.match(toCsv(clauses, CLAUSE_COLUMNS), /^Standard,Clause,Title,Approved records\r\n/);
});
