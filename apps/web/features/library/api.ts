/** Engineering library, FMEA, DOE and machine knowledge services (brief 106). AP, completeness, designs and
 *  statistics come from rules.fmea / rules.doe on the API; the web only shows them. Offline (no API configured) the
 *  services serve the generated demo data (./demo-data), keep edits in memory for the session, and refuse what only
 *  the API can do (scoring, analysis, file bytes, exports). Read-only toward the plant. */
import { api, API_CONFIGURED, createClient } from "@/lib/api";
import { loadSession, saveSession } from "@/lib/session-state";
import {
  DEMO_COMPARE, DEMO_DOES, DEMO_EFMEA, DEMO_FMEA, DEMO_FMEAS, DEMO_HISTORY, DEMO_ITEMS, DEMO_KNOWLEDGE, DEMO_MANUAL,
  DEMO_PFMEA_SUGGESTIONS, DEMO_SUGGEST,
} from "./demo-data";
import type {
  CompareOut, DecisionOut, Designs, DoeList, DoeStudy, Factor, Fmea, FmeaImport, FmeaRow, FmeaType,
  ItemList, Knowledge, LibraryItem, LibraryKind, PfmeaSuggestionList, ResponseDef, Results, Section, SectionNote,
  SuggestOut,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
export const OFFLINE = "Sample data: this runs on the API. Connect the app to an API to use it.";
export const OFFLINE_SCORES = "Sample data: AP and checks are computed on the API, so they show the last result, not your edits.";

let mock: { items: Record<string, LibraryItem>; fmeas: Record<string, Fmea>; does: Record<string, DoeStudy>; knowledge: Knowledge } | null = null;
const LIB_KEY = "racklore.mock.library.v1";
function demo() {
  if (!mock) {
    mock = loadSession<NonNullable<typeof mock>>(LIB_KEY);
  }
  if (!mock) {
    const items = Object.fromEntries(DEMO_ITEMS.map((i) => [i.id, i.id === DEMO_MANUAL.id ? DEMO_MANUAL : i]));
    const fmeas: Record<string, Fmea> = Object.fromEntries(DEMO_FMEAS.map((f) => [f.id, f]));
    fmeas[DEMO_FMEA.id] = DEMO_FMEA;
    fmeas[DEMO_EFMEA.id] = DEMO_EFMEA;
    mock = structuredClone({ items, fmeas, does: Object.fromEntries(DEMO_DOES.map((d) => [d.id, d])), knowledge: DEMO_KNOWLEDGE });
  }
  return mock;
}
function need<T>(x: T | undefined, what: string): T {
  if (!x) throw new Error(`${what} not found`);
  return structuredClone(x);
}

async function all<T>(path: string, query: Record<string, string | number | undefined> = {}): Promise<T[]> {
  const out: T[] = [];
  let cursor: string | null = null;
  for (let page = 0; page < 10; page++) {          // bounded: at most 2000 on one screen
    const r: { items: T[]; next_cursor: string | null } = await api.get(path, { query: { ...query, cursor: cursor ?? undefined, limit: 200 } });
    out.push(...r.items);
    cursor = r.next_cursor;
    if (!cursor) break;
  }
  return out;
}

// ---- library ------------------------------------------------------------------------------------

export async function listLibrary(lineId: string, opts: { kind?: LibraryKind[]; q?: string } = {}): Promise<LibraryItem[]> {
  if (!API_CONFIGURED) {
    await pause(150);
    const q = (opts.q ?? "").toLowerCase();
    return Object.values(demo().items).filter((i) => i.line_id === lineId && (!opts.kind?.length || opts.kind.includes(i.kind))
      && (!q || `${i.title} ${i.tags.join(" ")}`.toLowerCase().includes(q))).map((i) => structuredClone(i));
  }
  if (opts.kind?.length) {
    const qs = new URLSearchParams();
    opts.kind.forEach((k) => qs.append("kind", k));
    if (opts.q) qs.set("q", opts.q);
    qs.set("limit", "200");
    return (await api.get<ItemList>(`/lines/${enc(lineId)}/library?${qs}`)).items;
  }
  return all<LibraryItem>(`/lines/${enc(lineId)}/library`, { q: opts.q || undefined });
}

export async function getItem(id: string): Promise<LibraryItem> {
  if (!API_CONFIGURED) { await pause(80); return need(demo().items[id], "Item"); }
  return api.get<LibraryItem>(`/library/items/${enc(id)}`);
}

export interface UploadMeta { title: string; kind: LibraryKind; tags: string[]; machineId: string | null; description?: string; revScheme?: "letter" | "number" }

export async function uploadItem(lineId: string, file: File, meta: UploadMeta): Promise<LibraryItem> {
  if (!API_CONFIGURED) {
    await pause(250);
    const now = new Date().toISOString();
    const id = `item-new-${Object.keys(demo().items).length + 1}`;
    const rev = { ...structuredClone(DEMO_MANUAL.revisions![0]), id: `${id}-a`, item_id: id, label: "A", filename: file.name,
      media_type: file.type || null, size_bytes: file.size, status: "draft" as const, change_note: null, approver_name: null,
      released_at: null, released_by: null, superseded_at: null, created_at: now, previewable: false, file_path: null };
    const it: LibraryItem = { ...structuredClone(DEMO_ITEMS[0]), id, title: meta.title || file.name, kind: meta.kind,
      kind_label: meta.kind[0].toUpperCase() + meta.kind.slice(1), tags: meta.tags, machine_id: meta.machineId,
      machine_name: null, scope: meta.machineId ? "machine" : "line", description: meta.description ?? null, cad_part_id: null,
      current_revision_id: null, current_label: null, latest_revision_id: rev.id, latest_label: "A", latest_status: "draft",
      revision_count: 1, created_at: now, updated_at: now, revisions: [rev] };
    demo().items[id] = it;
    return structuredClone(it);
  }
  const form = new FormData();
  form.set("file", file);
  form.set("title", meta.title);
  form.set("kind", meta.kind);
  form.set("tags", meta.tags.join(", "));
  if (meta.machineId) form.set("machine_id", meta.machineId);
  if (meta.description) form.set("description", meta.description);
  if (meta.revScheme) form.set("rev_scheme", meta.revScheme);
  return api.post<LibraryItem>(`/lines/${enc(lineId)}/library`, { form, timeoutMs: 300_000 });
}

export async function uploadRevision(itemId: string, file: File, changeNote: string): Promise<LibraryItem> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE); }
  const form = new FormData();
  form.set("file", file);
  form.set("change_note", changeNote);
  return api.post<LibraryItem>(`/library/items/${enc(itemId)}/revisions`, { form, timeoutMs: 300_000 });
}

export async function releaseRevision(revisionId: string, approver: string): Promise<LibraryItem> {
  if (!API_CONFIGURED) {
    await pause(150);
    const it = Object.values(demo().items).find((i) => i.revisions?.some((r) => r.id === revisionId));
    if (!it?.revisions) throw new Error("Revision not found");
    const now = new Date().toISOString();
    for (const r of it.revisions) if (r.status === "released") { r.status = "superseded"; r.superseded_at = now; }
    const r = it.revisions.find((x) => x.id === revisionId)!;
    Object.assign(r, { status: "released", approver_name: approver, released_at: now });
    Object.assign(it, { current_revision_id: r.id, current_label: r.label, latest_status: it.revisions.at(-1)!.status });
    return structuredClone(it);
  }
  return api.post<LibraryItem>(`/library/revisions/${enc(revisionId)}/release`, { body: { approver_name: approver } });
}

export async function compareRevisions(itemId: string, a: string, b: string): Promise<CompareOut> {
  if (!API_CONFIGURED) {
    await pause(100);
    if (DEMO_COMPARE.item_id === itemId) return structuredClone(DEMO_COMPARE);
    throw new Error(OFFLINE);
  }
  return api.get<CompareOut>(`/library/items/${enc(itemId)}/compare`, { query: { a, b } });
}

export async function getDesigns(lineId: string): Promise<Designs> {
  if (!API_CONFIGURED) {
    await pause(120);
    return { items: Object.values(demo().items).filter((i) => i.line_id === lineId && (i.kind === "design" || i.kind === "fixture")), cad_parts: [] };
  }
  return api.get<Designs>(`/lines/${enc(lineId)}/designs`);
}

function filenameFrom(disposition: string | null, fallback: string): string {
  const m = disposition?.match(/filename="?([^";]+)"?/i);
  return m ? m[1] : fallback;
}

/** Fetches a file through the shared client (auth, tenant, request id). */
export async function fetchBlob(path: string, query?: Record<string, string | boolean>): Promise<{ blob: Blob; name: string }> {
  if (!API_CONFIGURED) { await pause(100); throw new Error(OFFLINE); }
  let blob: Blob | null = null;
  let disposition: string | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      disposition = res.headers.get("Content-Disposition");
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
    timeoutMs: 300_000,
  });
  await client.get(path, { query });
  if (!blob) throw new Error("Empty download");
  return { blob, name: filenameFrom(disposition, path.split("/").pop() ?? "download") };
}

export async function download(path: string, query?: Record<string, string | boolean>): Promise<string> {
  const { blob, name } = await fetchBlob(path, query);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return name;
}

export const exportLibraryZip = (lineId: string) => download(`/lines/${enc(lineId)}/library/export.zip`);

// ---- FMEA ---------------------------------------------------------------------------------------

export async function listFmeas(lineId: string): Promise<Fmea[]> {
  if (!API_CONFIGURED) { await pause(120); return Object.values(demo().fmeas).filter((f) => f.line_id === lineId).map((f) => structuredClone(f)); }
  return all<Fmea>(`/lines/${enc(lineId)}/fmeas`);
}

export async function getFmea(id: string): Promise<Fmea> {
  if (!API_CONFIGURED) { await pause(100); return need(demo().fmeas[id], "FMEA"); }
  return api.get<Fmea>(`/fmeas/${enc(id)}`);
}

export async function createFmea(lineId: string, type: FmeaType, title: string, machineId: string | null): Promise<Fmea> {
  if (!API_CONFIGURED) {
    await pause(150);
    const id = `fmea-new-${Object.keys(demo().fmeas).length + 1}`;
    const f: Fmea = { ...structuredClone(DEMO_EFMEA), id, family_id: id, type, title, machine_id: machineId, rows: [],
      row_count: 0, history: [], href: `/lines/${lineId}/engineering/fmea/${id}`,
      type_label: { pfmea: "Process FMEA", dfmea: "Design FMEA", efmea: "Equipment FMEA" }[type],
      item_label: { pfmea: "Process step", dfmea: "Item / component", efmea: "Machine / subsystem" }[type] };
    demo().fmeas[id] = f;
    saveSession(LIB_KEY, demo());
    return structuredClone(f);
  }
  return api.post<Fmea>(`/lines/${enc(lineId)}/fmeas`, { body: { type, title, machine_id: machineId, rows: [] } });
}

export async function saveFmea(f: Fmea, rows: { row: FmeaRow; source_pfmea_item_id: string | null }[]): Promise<Fmea> {
  if (!API_CONFIGURED) {
    await pause(150);
    const cur = demo().fmeas[f.id];
    const old = cur.rows ?? [];
    cur.rows = rows.map((r, i) => ({ row: r.row, source_pfmea_item_id: r.source_pfmea_item_id,
      score: old[i]?.score ?? { rpn: null, action_priority: null, complete: false }, issues: old[i]?.issues ?? [] }));
    cur.row_count = rows.length;
    return structuredClone(cur);
  }
  return api.put<Fmea>(`/fmeas/${enc(f.id)}`, { body: { rows } });
}

export async function releaseFmea(id: string, approver: string): Promise<Fmea> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE); }
  return api.post<Fmea>(`/fmeas/${enc(id)}/release`, { body: { approver_name: approver } });
}

export async function newFmeaRevision(id: string, changeNote: string): Promise<Fmea> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE); }
  return api.post<Fmea>(`/fmeas/${enc(id)}/revisions`, { body: { change_note: changeNote } });
}

export async function importFmea(lineId: string, file: File, type: FmeaType, title: string): Promise<FmeaImport> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE); }
  const form = new FormData();
  form.set("file", file);
  form.set("type", type);
  if (title) form.set("title", title);
  return api.post<FmeaImport>(`/lines/${enc(lineId)}/fmeas/import`, { form, timeoutMs: 120_000 });
}

export async function pfmeaSuggestions(id: string): Promise<PfmeaSuggestionList> {
  if (!API_CONFIGURED) {
    await pause(100);
    return demo().fmeas[id]?.type === "pfmea" && demo().fmeas[id]?.status === "draft"
      ? structuredClone(DEMO_PFMEA_SUGGESTIONS) : { items: [], note: DEMO_PFMEA_SUGGESTIONS.note };
  }
  return api.get<PfmeaSuggestionList>(`/fmeas/${enc(id)}/suggestions`);
}

export async function acceptPfmeaSuggestion(id: string, itemId: string): Promise<Fmea> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE); }
  return api.post<Fmea>(`/fmeas/${enc(id)}/suggestions/${enc(itemId)}/accept`);
}

// ---- DOE ----------------------------------------------------------------------------------------

export async function listDoes(lineId: string): Promise<DoeStudy[]> {
  if (!API_CONFIGURED) { await pause(120); return Object.values(demo().does).filter((d) => d.line_id === lineId).map((d) => structuredClone(d)); }
  return (await api.get<DoeList>(`/lines/${enc(lineId)}/does`, { query: { limit: 200 } })).items;
}

export async function getDoe(id: string): Promise<DoeStudy> {
  if (!API_CONFIGURED) { await pause(100); return need(demo().does[id], "Study"); }
  return api.get<DoeStudy>(`/does/${enc(id)}`);
}

export interface DoeCreate { title: string; objective?: string; machineId: string | null; factors: Factor[]; responses: ResponseDef[]; fraction: number }

export async function createDoe(lineId: string, body: DoeCreate): Promise<DoeStudy> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE); }
  return api.post<DoeStudy>(`/lines/${enc(lineId)}/does`, { body: { title: body.title, objective: body.objective || null,
    machine_id: body.machineId, factors: body.factors, responses: body.responses, fraction: body.fraction } });
}

export async function saveResults(id: string, results: Results): Promise<DoeStudy> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE); }
  return api.put<DoeStudy>(`/does/${enc(id)}/results`, { body: { results } });
}

// ---- machine knowledge --------------------------------------------------------------------------

export async function getKnowledge(machineId: string): Promise<Knowledge> {
  if (!API_CONFIGURED) {
    await pause(120);
    const k = demo().knowledge;
    if (k.machine_id !== machineId) {
      const m = encodeURIComponent(machineId);
      const links = { ...k.links, manuals: `/machines/${m}/manuals`, process: `/machines/${m}/process`, incidents: `/machines/${m}/incidents` };
      return { ...structuredClone(k), machine_id: machineId, machine_name: "", suggestions: [], documents: [], links,
        sections: k.sections.map((s) => ({ ...s, body: "", version: 0, edited_at: null, edited_by: null, note: null })) };
    }
    return structuredClone(k);
  }
  return api.get<Knowledge>(`/machines/${enc(machineId)}/knowledge`);
}

export async function saveSection(machineId: string, section: Section, body: string, baseVersion: number, note?: string): Promise<SectionNote> {
  if (!API_CONFIGURED) {
    await pause(150);
    const k = demo().knowledge;
    const s = k.sections.find((x) => x.section === section)!;
    if (k.machine_id !== machineId) throw new Error(OFFLINE);
    if (s.version !== baseVersion) throw new Error("Someone saved this section since you opened it; reload and edit again");
    Object.assign(s, { body, version: s.version + 1, note: note ?? null, edited_at: new Date().toISOString(), restored_from: null, suggestion_id: null });
    return structuredClone(s);
  }
  return api.put<SectionNote>(`/machines/${enc(machineId)}/knowledge/${section}`, { body: { body, base_version: baseVersion, note: note || null } });
}

export async function sectionHistory(machineId: string, section: Section): Promise<SectionNote[]> {
  if (!API_CONFIGURED) {
    await pause(100);
    const cur = demo().knowledge.sections.find((x) => x.section === section);
    if (section === "known_issues" && demo().knowledge.machine_id === machineId) return structuredClone(DEMO_HISTORY);
    return cur && cur.version ? [structuredClone(cur)] : [];
  }
  return api.get<SectionNote[]>(`/machines/${enc(machineId)}/knowledge/${section}/history`);
}

export async function restoreSection(machineId: string, section: Section, version: number): Promise<SectionNote> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE); }
  return api.post<SectionNote>(`/machines/${enc(machineId)}/knowledge/${section}/restore`, { body: { version } });
}

export async function suggestKnowledge(machineId: string): Promise<SuggestOut> {
  if (!API_CONFIGURED) {
    await pause(400);
    return demo().knowledge.machine_id === machineId ? { ...structuredClone(DEMO_SUGGEST), created: [] , ai_status: "no_sources",
      message: "Sample data: the suggestions below were made from the cap jam incident and its 8D." }
      : { ai_status: "no_sources", message: OFFLINE, created: [], dropped: [], sources_seen: 0 };
  }
  return api.post<SuggestOut>(`/machines/${enc(machineId)}/knowledge/suggest`);
}

export async function decideSuggestion(id: string, decision: "accept" | "reject", text?: string): Promise<DecisionOut> {
  if (!API_CONFIGURED) {
    await pause(150);
    const k = demo().knowledge;
    const sug = k.suggestions.find((x) => x.id === id);
    if (!sug) throw new Error("Suggestion not found");
    k.suggestions = k.suggestions.filter((x) => x.id !== id);
    const done = { ...sug, status: decision === "accept" ? "accepted" as const : "rejected" as const, accepted_text: decision === "accept" ? (text ?? sug.text) : null, decided_at: new Date().toISOString() };
    if (decision === "reject") return { suggestion: done, section: null };
    const s = k.sections.find((x) => x.section === sug.section)!;
    Object.assign(s, { body: (s.body.trim() ? `${s.body.trimEnd()}\n` : "") + `- ${text ?? sug.text}`, version: s.version + 1,
      note: "Accepted AI suggestion", suggestion_id: id, edited_at: new Date().toISOString() });
    return { suggestion: done, section: structuredClone(s) };
  }
  return api.post<DecisionOut>(`/knowledge/suggestions/${enc(id)}/decision`, { body: { decision, text } });
}

export async function machineLibrary(machineId: string): Promise<LibraryItem[]> {
  if (!API_CONFIGURED) { await pause(80); return Object.values(demo().items).filter((i) => i.machine_id === machineId).map((i) => structuredClone(i)); }
  return (await api.get<ItemList>(`/machines/${enc(machineId)}/library`)).items;
}
