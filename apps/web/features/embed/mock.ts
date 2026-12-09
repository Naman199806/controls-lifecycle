/** Sample data for mock mode (no API configured) and the screenshots. Synthetic. */
import type { ChatInstall, ChatLogEntry, EmbedLine, EmbedMachine, EmbedToken } from "./types";

const T0 = "2026-12-08T06:10:00Z";

export function mockMachine(id: string): EmbedMachine {
  return {
    machine: { id, name: "Robot 4", line_id: "line-4", line_name: "Line 4 · Body in white", plant_name: "Plant 2" },
    scope: "machine",
    view_only: true,
    open_faults: [{
      id: "f1", title: "J2 pulse coder disconnected", severity: 1, fault_code: "SRVO-068", started_at: T0,
      meaning: "Serial pulse coder communication lost on axis J2.",
      remedy: "Check the J2 encoder cable and connector; reseat, then reset from the pendant.",
      manual: "R-2000iC maintenance manual.pdf", page: 214, quote: "SRVO-068 DTERR alarm (Group:i Axis:j)",
      rung: { citation: "MainProgram/Faults rung 12", program: "MainProgram", routine: "Faults", number: 12,
              comment: "Robot 4 servo fault to line PLC", text: "XIC(R4_ServoFault) OTE(Line4_R4_Fault)" },
    }],
    fixes: [
      { source: "work_order", id: "wo1", title: "WO-1182 Robot 4 stopped", fix: "Replaced J2 encoder cable (chafed at the base).", fault_code: "SRVO-068", done_at: "2026-10-02T09:00:00Z" },
      { source: "incident", id: "in1", title: "SRVO-068 at shift start", fix: "Reseated J2 connector, ran 2 h without repeat.", fault_code: "SRVO-068", done_at: "2026-08-14T07:30:00Z" },
    ],
    spares: [
      { catalog_number: "A860-2020-T301", raw_catalog_number: "A860-2020-T301", installed: 1, on_shelf: 2, locations: ["Main storeroom · bin B-14"] },
      { catalog_number: "A660-2005-T505", raw_catalog_number: "A660-2005-T505", installed: 1, on_shelf: 0, locations: [] },
    ],
    sops: [{ id: "s1", title: "Robot 4 J2 encoder cable swap", kind: "repair", fault_code: "SRVO-068" }],
    app_path: `/machines/${id}`,
    fetched_at: T0,
  };
}

export function mockLine(id: string): EmbedLine {
  return {
    line_id: id, line_name: "Line 4 · Body in white", plant_name: "Plant 2", view_only: true, fetched_at: T0,
    machines: [
      { id: "m4", name: "Robot 4", open_faults: 1, top_title: "J2 pulse coder disconnected", top_code: "SRVO-068", top_severity: 1, top_started_at: T0 },
      { id: "m7", name: "Sealer 2", open_faults: 1, top_title: "Low bead pressure", top_code: "E-101", top_severity: 3, top_started_at: "2026-12-07T21:40:00Z" },
      { id: "m3", name: "Robot 3", open_faults: 0, top_title: null, top_code: null, top_severity: null, top_started_at: null },
      { id: "m9", name: "Weld controller 9", open_faults: 0, top_title: null, top_code: null, top_severity: null, top_started_at: null },
    ],
  };
}

export const MOCK_TOKENS: EmbedToken[] = [{
  id: "tok1", scope: "machine", machine_id: "m4", line_id: null, prefix: "emb_Xy12ab", label: "MaintainX asset tab",
  allowed_origins: ["https://acme.maintainx.com"], expires_at: "2027-12-08T00:00:00Z", revoked: false, revoked_at: null,
  last_used_at: T0, created_at: "2026-12-01T10:00:00Z", embed_path: "/embed/machine/m4",
}];

export const MOCK_INSTALLS: ChatInstall[] = [{
  id: "ci1", platform: "slack", workspace_id: "T0RACKLORE1", workspace_name: "Acme Plant 2", status: "active",
  secret_ref: null, channels: [{ channel_id: "C0LINE0004", line_id: "line-4", name: "#line-4" }], created_at: T0,
}];

export const MOCK_LOG: ChatLogEntry[] = [{
  id: "cl1", channel_id: "C0LINE0004", line_id: "line-4", machine_id: "m4", fault_code: "SRVO-068",
  question: "@Racklore SRVO-068 on robot 4", asked_by: "Sam Ortiz", status: "answered", answer_id: "a1",
  answer: { headline: "Robot 4 · SRVO-068", status: "answered", citations: [{ n: 1, label: "Fault table SRVO-068, R-2000iC maintenance manual.pdf p.214" }] },
  created_at: T0, answered_at: T0,
}];
