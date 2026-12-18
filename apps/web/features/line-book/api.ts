"use client";
/** Line book services (brief 202). With the API configured every call goes to services/api routes/line_book.py through the
 *  shared client; offline they run on the browser demo in ./mock with the same shapes. Read-only toward plant systems: an
 *  approved setpoint is a record and an instruction to people, never a write to a PLC, MES or CMMS. */
import { api, API_CONFIGURED, createClient } from "@/lib/api";
import { mockBook, AUDIT_HEAD, getActor } from "./mock";
import type {
  Ack, ChangeDetail, ChangeIn, ChangeSummary, Content, Diff, KeyFacts, Overview, Page, SearchHit, Section, Settings, Unacknowledged, Version,
} from "./types";

export { API_CONFIGURED as BOOK_USE_API };
const enc = encodeURIComponent;
const NAME_KEY = "racklore.book.name.v1";

/** Who is posting. Offline: the demo person. With the API: the name this person typed once (the server records who and when). */
export function myName(): string {
  if (!API_CONFIGURED) return getActor().name;
  try { return window.localStorage.getItem(NAME_KEY) || ""; } catch { return ""; }
}
export function setMyName(name: string): void { try { window.localStorage.setItem(NAME_KEY, name.trim()); } catch { /* private mode: asked again next time */ } }
const who = () => myName() || "Someone";

export const book = {
  overview: (plantId: string): Promise<Overview> => API_CONFIGURED ? api.get(`/plants/${enc(plantId)}/book`) : mockBook.overview(plantId),
  linePage: (lineId: string): Promise<Page> => API_CONFIGURED ? api.get(`/lines/${enc(lineId)}/book`, { query: { your_name: who() } }) : mockBook.linePage(lineId),
  machinePage: (machineId: string): Promise<Page> => API_CONFIGURED ? api.get(`/machines/${enc(machineId)}/book`, { query: { your_name: who() } }) : mockBook.machinePage(machineId),
  plantPage: (plantId: string): Promise<Page> => API_CONFIGURED ? api.get(`/plants/${enc(plantId)}/book/page`, { query: { your_name: who() } }) : mockBook.plantPage(plantId),
  page: (id: string): Promise<Page> => API_CONFIGURED ? api.get(`/book/pages/${enc(id)}`) : mockBook.page(id),
  createPage: (plantId: string, body: { title: string; restricted?: boolean; sections?: string[] }): Promise<Page> =>
    API_CONFIGURED ? api.post(`/plants/${enc(plantId)}/book/pages`, { body: { ...body, your_name: who() } }) : mockBook.createPage(plantId, body),
  patchPage: (id: string, body: { title?: string; restricted?: boolean }): Promise<Page> => API_CONFIGURED ? api.patch(`/book/pages/${enc(id)}`, { body }) : mockBook.patchPage(id, body),
  /** Archive hides a free page from the lists and keeps everything on it; `archived: false` restores it (this is what Undo calls). */
  archivePage: (id: string, archived: boolean): Promise<Page> =>
    API_CONFIGURED ? api.post(`/book/pages/${enc(id)}/archive`, { body: { archived } }) : mockBook.archivePage(id, archived),
  addSection: (pageId: string, type: string, title?: string): Promise<Section> =>
    API_CONFIGURED ? api.post(`/book/pages/${enc(pageId)}/sections`, { body: { type, title: title || null, your_name: who() } }) : mockBook.addSection(pageId, type, title),
  saveSection: (id: string, body: { content: Content; title?: string | null; base_version?: number | null; summary?: string }): Promise<Section> =>
    API_CONFIGURED ? api.put(`/book/sections/${enc(id)}`, { body: { ...body, your_name: who() } }) : mockBook.saveSection(id, body),
  revert: (id: string, version: number): Promise<Section> =>
    API_CONFIGURED ? api.post(`/book/sections/${enc(id)}/revert`, { body: { version, your_name: who() } }) : mockBook.revert(id, version),
  versions: (id: string): Promise<Version[]> => API_CONFIGURED ? api.get(`/book/sections/${enc(id)}/versions`) : mockBook.versions(id),
  version: (id: string, n: number): Promise<Section> => API_CONFIGURED ? api.get(`/book/sections/${enc(id)}/versions/${n}`) : mockBook.version(id, n),
  diff: (id: string, n: number, against?: number): Promise<Diff> =>
    API_CONFIGURED ? api.get(`/book/sections/${enc(id)}/versions/${n}/diff`, { query: { against } }) : mockBook.diff(id, n, against),
  propose: (sectionId: string, body: ChangeIn): Promise<ChangeDetail> =>
    API_CONFIGURED ? api.post(`/book/sections/${enc(sectionId)}/changes`, { body: { ...body, your_name: who() } }) : mockBook.propose(sectionId, body),
  changes: async (plantId: string, f: { status?: string; waiting_for_me?: boolean; mine?: boolean; page_id?: string; line_id?: string } = {}): Promise<ChangeSummary[]> =>
    API_CONFIGURED ? (await api.get<{ items: ChangeSummary[] }>(`/plants/${enc(plantId)}/book/changes`, { query: f })).items : mockBook.changes(plantId, f),
  change: (id: string): Promise<ChangeDetail> => API_CONFIGURED ? api.get(`/book/changes/${enc(id)}`) : mockBook.change(id),
  patchChange: (id: string, body: Partial<ChangeIn>): Promise<ChangeDetail> =>
    API_CONFIGURED ? api.patch(`/book/changes/${enc(id)}`, { body: { ...body, your_name: who() } }) : mockBook.patchChange(id, body),
  submit: (id: string): Promise<ChangeDetail> => API_CONFIGURED ? api.post(`/book/changes/${enc(id)}/submit`, { body: { your_name: who() } }) : mockBook.submit(id),
  withdraw: (id: string, reason = ""): Promise<ChangeDetail> =>
    API_CONFIGURED ? api.post(`/book/changes/${enc(id)}/withdraw`, { body: { your_name: who(), reason } }) : mockBook.withdraw(id, reason),
  comment: (id: string, text: string): Promise<ChangeDetail> =>
    API_CONFIGURED ? api.post(`/book/changes/${enc(id)}/comments`, { body: { text, your_name: who() } }) : mockBook.comment(id, text),
  decide: (id: string, teamId: string, decision: "approve" | "reject" | "changes", comment = ""): Promise<ChangeDetail> =>
    API_CONFIGURED ? api.post(`/book/changes/${enc(id)}/decisions`, { body: { team_id: teamId, decision, comment, your_name: who() } }) : mockBook.decide(id, teamId, decision, comment),
  myAcks: (): Promise<Ack[]> => API_CONFIGURED ? api.get("/book/acks/mine") : mockBook.myAcks(),
  ack: (id: string): Promise<Ack> => API_CONFIGURED ? api.post(`/book/acks/${enc(id)}/ack`) : mockBook.ack(id),
  unacknowledged: (lineId: string): Promise<Unacknowledged> => API_CONFIGURED ? api.get(`/lines/${enc(lineId)}/book/unacknowledged`) : mockBook.unacknowledged(lineId),
  settings: (plantId: string): Promise<Settings> => API_CONFIGURED ? api.get(`/plants/${enc(plantId)}/book/settings`) : mockBook.settings(plantId),
  setType: (plantId: string, key: string, patch: { controlled?: boolean; team_ids?: string[]; ack?: boolean }): Promise<Settings> =>
    API_CONFIGURED ? api.put(`/plants/${enc(plantId)}/book/settings/${enc(key)}`, { body: patch }) : mockBook.setType(plantId, key, patch),
  makeGeneral: (plantId: string, key: string, reason: string): Promise<ChangeDetail> =>
    API_CONFIGURED ? api.post(`/plants/${enc(plantId)}/book/settings/${enc(key)}/make-general`, { body: { reason, your_name: who() } }) : mockBook.makeGeneral(plantId, key, reason),
  search: (plantId: string, q: string): Promise<SearchHit[]> => API_CONFIGURED ? api.get(`/plants/${enc(plantId)}/book/search`, { query: { q } }) : mockBook.search(plantId, q),
  keyFacts: (pageId: string): Promise<KeyFacts> => API_CONFIGURED ? api.get(`/book/pages/${enc(pageId)}/key-facts`) : mockBook.keyFacts(pageId),
};

function save(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
const csvCell = (v: string) => { const t = /^[=+\-@\t\r]/.test(v) ? `'${v}` : v; return /[",\r\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };

/** The full history (who changed, who approved, when published) as CSV or PDF. Offline: a CSV of the demo's history. */
export async function downloadHistory(plantId: string, format: "csv" | "pdf", pageId?: string): Promise<string> {
  const stem = `line-book-history-${new Date().toISOString().slice(0, 10)}`;
  if (!API_CONFIGURED) {
    if (format === "pdf") throw new Error("The PDF export needs the Racklore server. The CSV works offline.");
    const { head, rows } = await mockBook.auditRows(plantId, pageId);
    save(new Blob(["\ufeff" + [head, ...rows].map((r) => r.map(csvCell).join(",")).join("\r\n")], { type: "text/csv" }), `${stem}.csv`);
    return `${stem}.csv`;
  }
  let blob: Blob | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
    timeoutMs: 120_000,
  });
  await client.get(`/plants/${enc(plantId)}/book/audit`, { query: { format, page_id: pageId } });
  if (blob) save(blob, `${stem}.${format}`);
  return `${stem}.${format}`;
}
export { AUDIT_HEAD };
