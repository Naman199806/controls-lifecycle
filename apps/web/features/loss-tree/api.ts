"use client";
/** Loss tree and fault-map services (brief 213). With the API configured every call goes to services/api routes/loss_tree.py through
 *  the shared client; offline they run on the browser demo in ./mock with the same shapes. Read-only toward plant systems. */
import { api, API_CONFIGURED } from "@/lib/api";
import { MOCK_PLANT, mockLoss } from "./mock";
import type { Candidate, Change, MapCsv, MapLine, MapOp, NodeIn, Overview, Preview, Reason, Suggest, Tree, Unmapped } from "./types";

export { API_CONFIGURED as LOSS_USE_API };
const enc = encodeURIComponent;
const NAME_KEY = "racklore.loss.name.v1";

/** Who is acting. The server records who and when; the name is typed once (the demo needs none). */
export function myName(): string {
  if (!API_CONFIGURED) return "Demo person";
  try { return window.localStorage.getItem(NAME_KEY) || ""; } catch { return ""; }
}
export function setMyName(name: string): void { try { window.localStorage.setItem(NAME_KEY, name.trim()); } catch { /* asked again next time */ } }
const who = () => myName() || "Someone";
const p = (plantId: string) => `/plants/${enc(plantId)}/loss-tree`;

export const loss = {
  overview: (plantId: string): Promise<Overview> => (API_CONFIGURED ? api.get(p(plantId)) : mockLoss.overview()),
  start: (plantId: string): Promise<Tree> => (API_CONFIGURED ? api.post(`${p(plantId)}/start`, { body: { your_name: who() } }) : mockLoss.start()),
  save: (plantId: string, nodes: NodeIn[], summary = ""): Promise<Tree> => (API_CONFIGURED ? api.put(p(plantId), { body: { nodes, summary, your_name: who() } }) : mockLoss.save(nodes)),
  importTree: (plantId: string, csv_text: string): Promise<Tree> => (API_CONFIGURED ? api.post(`${p(plantId)}/import`, { body: { csv_text, your_name: who() } }) : mockLoss.importTree(csv_text)),
  goLive: (plantId: string): Promise<Tree> => (API_CONFIGURED ? api.post(`${p(plantId)}/go-live`, { body: { your_name: who() } }) : mockLoss.goLive()),
  reasons: (plantId: string): Promise<Reason[]> => (API_CONFIGURED ? api.get(`${p(plantId)}/reasons`) : mockLoss.reasons()),
  faultMap: (plantId: string): Promise<MapLine[]> => (API_CONFIGURED ? api.get(`${p(plantId)}/fault-map`) : mockLoss.faultMap()),
  suggest: (plantId: string, machineId: string, code: string): Promise<Suggest | null> =>
    API_CONFIGURED ? api.get(`${p(plantId)}/fault-map/suggest`, { query: { machine_id: machineId, fault_code: code } }) : mockLoss.suggest(machineId, code),
  unmapped: (plantId: string): Promise<Unmapped> => (API_CONFIGURED ? api.get(`${p(plantId)}/fault-map/unmapped`) : mockLoss.unmapped()),
  candidates: (plantId: string): Promise<Candidate[]> => (API_CONFIGURED ? api.get(`${p(plantId)}/fault-map/candidates`) : mockLoss.candidates()),
  saveMap: (plantId: string, lines: MapOp[], source: "manual" | "csv" | "record" = "manual"): Promise<{ lines: number; map: MapLine[] }> =>
    API_CONFIGURED ? api.put(`${p(plantId)}/fault-map`, { body: { lines, source, your_name: who() } }) : mockLoss.saveMap(lines),
  importMap: (plantId: string, csv_text: string, apply: boolean): Promise<MapCsv> =>
    API_CONFIGURED ? api.post(`${p(plantId)}/fault-map/import`, { body: { csv_text, apply, your_name: who() } }) : mockLoss.importMap(csv_text, apply),
  preview: (plantId: string, target: "tree" | "fault_map", proposed: Record<string, unknown>): Promise<Preview> =>
    API_CONFIGURED ? api.post(`${p(plantId)}/changes/preview`, { body: { target, proposed } }) : mockLoss.preview(target, proposed),
  propose: (plantId: string, b: { target: "tree" | "fault_map"; proposed: Record<string, unknown>; title: string; reason: string; submit: boolean }): Promise<Change> =>
    API_CONFIGURED ? api.post(`${p(plantId)}/changes`, { body: { ...b, your_name: who() } }) : mockLoss.propose({ ...b, your_name: who() }),
  changes: (plantId: string): Promise<Change[]> => (API_CONFIGURED ? api.get(`${p(plantId)}/changes`) : mockLoss.changes()),
  submit: (id: string): Promise<Change> => (API_CONFIGURED ? api.post(`/loss-tree/changes/${enc(id)}/submit`, { body: { your_name: who() } }) : mockLoss.submit(id)),
  withdraw: (id: string): Promise<Change> => (API_CONFIGURED ? api.post(`/loss-tree/changes/${enc(id)}/withdraw`, { body: { your_name: who(), reason: "" } }) : mockLoss.withdraw(id)),
  decide: (id: string, teamId: string, teamName: string, decision: "approve" | "reject" | "changes", comment = ""): Promise<Change> =>
    API_CONFIGURED ? api.post(`/loss-tree/changes/${enc(id)}/decisions`, { body: { team_id: teamId, decision, comment, your_name: who() } })
      : mockLoss.decide(id, teamId, decision, comment, `${teamName} lead (demo)`),
};
export { MOCK_PLANT };
