/** Offline stand-in for GET /lines/{id}/readiness (no API configured): a messy sample line. The real score and
 *  ranking come from rules.readiness on the server; this only lets the screen be seen. */
import type { Readiness } from "./types";

export function mockReadiness(lineId: string): Readiness {
  const m = (id: string, name: string, can: string[], cannot: [string, string][]) => ({
    machine_id: id, name, can: can.map((text) => ({ text, fix_kind: null })),
    cannot: cannot.map(([text, fix_kind]) => ({ text, fix_kind })),
  });
  const fix = (rank: number, kind: string, text: string, unlocks: number, points: number, id: string | null, name: string | null, href: string) =>
    ({ rank, kind, text, unlocks, points, machine_id: id, machine_name: name, href });
  const lab = "11111111-1111-4111-8111-111111111111";
  const fil = "22222222-2222-4222-8222-222222222222";
  return {
    line_id: lineId, line_name: "Line 2", score: 14, fixes_total: 16,
    parts: [
      { key: "manuals", label: "Machines with a manual", weight: 20, have: 0, total: 3, points: 0 },
      { key: "plc", label: "Machines with a PLC project loaded", weight: 15, have: 1, total: 3, points: 5 },
      { key: "catalog", label: "Parts with a catalog number", weight: 15, have: 2, total: 23, points: 1.3 },
      { key: "spares", label: "Parts with a spare in stock and a location", weight: 15, have: 0, total: 23, points: 0 },
      { key: "fault_history", label: "Months of fault history", weight: 10, have: 3, total: 6, points: 5 },
      { key: "guides", label: "Machines with a line main guide", weight: 10, have: 0, total: 3, points: 0 },
      { key: "kpi", label: "KPI feed connected", weight: 10, have: 0, total: 1, points: 0 },
      { key: "stewards", label: "Owner and backup set", weight: 5, have: 1, total: 2, points: 2.5 },
    ],
    fixes: [
      fix(1, "upload_manual", "Upload the manual for Line 2 labeller: 14 past faults would get a cited answer.", 14, 6.7, lab, "Line 2 labeller", `/machines/${lab}/manuals`),
      fix(2, "load_plc", "Load the PLC project for Line 2 labeller: faults could be traced through its logic.", 14, 5, lab, "Line 2 labeller", `/machines/${lab}`),
      fix(3, "match_parts", "Match 10 parts on Line 2 labeller to a catalog number: replacements could be checked.", 10, 6.5, lab, "Line 2 labeller", `/machines/${lab}`),
      fix(4, "upload_manual", "Upload the manual for Line 2 filler: 4 past faults would get a cited answer.", 4, 6.7, fil, "Line 2 filler", `/machines/${fil}/manuals`),
      fix(5, "load_plc", "Load the PLC project for Line 2 filler: faults could be traced through its logic.", 4, 5, fil, "Line 2 filler", `/machines/${fil}`),
      fix(6, "connect_kpi", "Connect the KPI feed: downtime and OEE answers for 3 machines.", 3, 10, null, null, `/lines/${lineId}/kpis`),
      fix(7, "add_spare_stock", "Record stock and shelf location for 2 parts on Line 2 filler: 'is it on the shelf and where' could be answered.", 2, 1.3, fil, "Line 2 filler", `/machines/${fil}`),
      fix(8, "add_guide", "Publish a line main guide for Line 2 filler: the floor would get one reviewed procedure.", 0, 3.3, fil, "Line 2 filler", `/lines/${lineId}/hub`),
      fix(9, "set_stewards", "Name a backup for this line so reviews and questions have someone.", 0, 2.5, null, null, `/lines/${lineId}/hub/stewards`),
      fix(10, "import_fault_history", "Import more fault history: 3 months on record, 6 makes repeat faults visible.", 0, 5, null, null, `/lines/${lineId}/kpis`),
    ],
    machines: [
      m(lab, "Line 2 labeller", ["Answer from 14 past faults on this machine."], [
        ["Cite the manual on a fault code: no manual has been read yet.", "upload_manual"],
        ["Trace a fault through the PLC logic: no PLC project is loaded.", "load_plc"],
        ["Check replacements for 10 parts without a catalog number.", "match_parts"]]),
      m(fil, "Line 2 filler", ["Trace a fault through the PLC logic.", "Answer from 4 past faults on this machine."], [
        ["Cite the manual on a fault code: no manual has been read yet.", "upload_manual"],
        ["Say where the spare is for 2 parts: no stock or location recorded.", "add_spare_stock"]]),
    ],
  };
}
