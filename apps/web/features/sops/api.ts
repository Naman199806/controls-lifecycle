/** SOP, one-point lesson and skills-matrix services (brief 95). Every check (may it be approved, what the evidence
 *  proposes, where the gaps are) comes from rules.sop on the API; the web only shows it. Offline (no API configured)
 *  they serve the generated demo data (./demo-data), keep edits in memory for the session, keep the last
 *  API-computed check (it cannot be rerun in the browser) and refuse PDF export. Read-only toward the plant. */
import { api, API_CONFIGURED, createClient } from "@/lib/api";
import { loadSession, saveSession } from "@/lib/session-state";
import { DEMO_MATRIX, DEMO_OPL_APPROVED, DEMO_SIGNOFFS, DEMO_SOP_APPROVED, DEMO_SOP_DRAFT } from "./demo-data";
import type { Cell, Matrix, Person, Signoff, Sop, SopDoc, SopKind, SopList, SopMatch, SopStatus } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export const OFFLINE_CHECK = "Sample data: the safety check runs on the API, so it shows the last result, not your edits.";
export const OFFLINE_PDF = "Sample data: the PDF is made on the API. Connect the app to an API to print.";
export const OFFLINE_LEVEL = "Sample data: levels are confirmed on the API. Connect the app to an API to confirm.";

let mock: { sops: Record<string, Sop>; matrix: Matrix; signoffs: Signoff[] } | null = null;
const SOP_KEY = "racklore.mock.sops.v1";
function demo() {
  if (!mock) {
    mock = loadSession<NonNullable<typeof mock>>(SOP_KEY) ?? structuredClone({
      sops: { [DEMO_SOP_APPROVED.id]: DEMO_SOP_APPROVED, [DEMO_OPL_APPROVED.id]: DEMO_OPL_APPROVED, [DEMO_SOP_DRAFT.id]: DEMO_SOP_DRAFT },
      matrix: DEMO_MATRIX, signoffs: DEMO_SIGNOFFS,
    });
  }
  return mock;
}
function find(id: string): Sop {
  const x = demo().sops[id];
  if (!x) throw new Error("SOP not found");
  return x;
}
function put(x: Sop): Sop {
  demo().sops[x.id] = x;
  saveSession(SOP_KEY, demo());
  return structuredClone(x);
}

export async function listSops(lineId: string, opts: { kind?: SopKind; status?: SopStatus } = {}): Promise<Sop[]> {
  if (!API_CONFIGURED) {
    await pause(150);
    return Object.values(demo().sops).filter((x) => x.line_id === lineId && (!opts.kind || x.kind === opts.kind)
      && (!opts.status || x.status === opts.status)).map((x) => structuredClone(x));
  }
  const out: Sop[] = [];
  let cursor: string | null = null;
  for (let page = 0; page < 10; page++) {          // bounded: at most 2000 per line on one screen
    const r: SopList = await api.get<SopList>(`/lines/${enc(lineId)}/sops`,
      { query: { kind: opts.kind, status: opts.status, cursor: cursor ?? undefined, limit: 200 } });
    out.push(...r.items);
    cursor = r.next_cursor;
    if (!cursor) break;
  }
  return out;
}

export async function getSop(id: string): Promise<Sop> {
  if (!API_CONFIGURED) { await pause(100); return structuredClone(find(id)); }
  return api.get<Sop>(`/sops/${enc(id)}`);
}

export async function createSop(lineId: string, kind: SopKind, title: string, machineId?: string | null): Promise<Sop> {
  if (!API_CONFIGURED) {
    await pause(250);
    const now = new Date().toISOString();
    const id = `sop-new-${Object.keys(demo().sops).length + 1}`;
    const base = DEMO_SOP_DRAFT;
    const doc: SopDoc = { kind, hazards: [], ppe: [], tools: [], parts: [], steps: [], cautions: [], key_point: "", photo: null };
    return put({ ...structuredClone(base), id, kind, title, doc, status: "draft", version: 1, machine_id: machineId ?? null,
      machine_name: null, fault_code: null, source_incident_id: null, source_report_id: null, approved_at: null, approved_by: null,
      created_at: now, updated_at: now, href: `/lines/${lineId}/sops/${id}`, phone_href: `/lines/${lineId}/sops/${id}?view=phone`,
      draft: { ai_status: "skipped", message: null, model: null, label: "", items: {}, dropped: [] },
      check: { ...base.check, ready: false, issues: [
        { code: "no_hazards", message: "List the hazards of this task before it can be approved", field: "hazards", blocking: true },
        { code: "no_ppe", message: "List the PPE needed for this task", field: "ppe", blocking: true },
      ] },
      history: [{ version: 1, from_status: null, to_status: "draft", reason: null, changed_by: "you", changed_at: now }] });
  }
  return api.post<Sop>(`/lines/${enc(lineId)}/sops`, { body: { kind, title, machine_id: machineId ?? null } });
}

/** One click on a resolved incident or an approved 3D / 8D: the API drafts it (cited) from the record. */
export async function createSopFrom(source: { incidentId?: string; reportId?: string }, kind: SopKind): Promise<Sop> {
  if (!API_CONFIGURED) {
    await pause(600);
    return structuredClone(kind === "opl" ? find(DEMO_OPL_APPROVED.id) : find(DEMO_SOP_DRAFT.id));
  }
  const path = source.reportId ? `/problem-reports/${enc(source.reportId)}/sops` : `/incidents/${enc(source.incidentId ?? "")}/sops`;
  return api.post<Sop>(path, { body: { kind, draft: true }, timeoutMs: 120_000 });
}

export async function saveSop(id: string, title: string, doc: SopDoc): Promise<Sop> {
  if (!API_CONFIGURED) {
    await pause(200);
    const x = find(id);
    if (x.status !== "draft") throw new Error("An SOP in review or approved cannot be edited; reopen it as a draft.");
    return put({ ...x, title, doc: structuredClone(doc), updated_at: new Date().toISOString() });
  }
  return api.put<Sop>(`/sops/${enc(id)}`, { body: { title, doc } });
}

export async function setSopStatus(id: string, to: SopStatus, reason?: string): Promise<Sop> {
  if (!API_CONFIGURED) {
    await pause(250);
    const x = find(id);
    if (to !== "draft" && !x.check.ready) {
      throw new Error("Not ready: " + x.check.issues.filter((i) => i.blocking).map((i) => i.message).join("; "));
    }
    const now = new Date().toISOString();
    const version = x.status === "approved" && to === "draft" ? x.version + 1 : x.version;
    const history = [...(x.history ?? []), { version, from_status: x.status, to_status: to, reason: reason ?? null,
      changed_by: "you", changed_at: now }];
    return put({ ...x, status: to, version, history, approved_by: to === "approved" ? "you" : null,
      approved_at: to === "approved" ? now : null });
  }
  return api.post<Sop>(`/sops/${enc(id)}/status`, { body: { status: to, reason: reason || null } });
}

export async function listSignoffs(id: string): Promise<Signoff[]> {
  if (!API_CONFIGURED) { await pause(100); return structuredClone(demo().signoffs.filter((o) => o.sop_id === id)); }
  return (await api.get<{ items: Signoff[] }>(`/sops/${enc(id)}/signoffs`)).items;
}

export async function signOff(id: string, personId: string, trainerId: string | null, note: string): Promise<Signoff> {
  if (!API_CONFIGURED) {
    await pause(200);
    const x = find(id);
    if (x.status !== "approved") throw new Error("Only an approved SOP can be signed off.");
    const people = demo().matrix.people;
    const p = people.find((q) => q.id === personId);
    const t = people.find((q) => q.id === trainerId);
    if (!p) throw new Error("Person not found");
    if (demo().signoffs.some((o) => o.sop_id === id && o.person_id === personId && o.sop_version === x.version)) {
      throw new Error(`Already signed off on version ${x.version}`);
    }
    const o: Signoff = { id: `so-${demo().signoffs.length + 1}`, sop_id: id, sop_version: x.version, sop_title: x.title,
      person_id: p.id, person_name: p.name, trainer_person_id: t?.id ?? null, trainer_name: t?.name ?? null,
      note: note || null, signed_at: new Date().toISOString() };
    demo().signoffs.push(o);
    return structuredClone(o);
  }
  return api.post<Signoff>(`/sops/${enc(id)}/signoffs`, { body: { person_id: personId, trainer_person_id: trainerId, note: note || null } });
}

/** Approved SOPs for a machine, the fault code's first: for troubleshoot and the HMI view. */
export async function machineSops(machineId: string, faultCode?: string | null): Promise<SopMatch[]> {
  if (!API_CONFIGURED) {
    await pause(100);
    const code = (faultCode ?? "").trim().toUpperCase();
    return Object.values(demo().sops).filter((x) => x.machine_id === machineId && x.status === "approved")
      .map((x) => ({ id: x.id, kind: x.kind, title: x.title, fault_code: x.fault_code, version: x.version,
        match: code && x.fault_code === code ? "fault_code" as const : "machine" as const, href: x.href, phone_href: x.phone_href }))
      .filter((m) => !m.fault_code || m.match === "fault_code" || !code)
      .sort((a, b) => (a.match === b.match ? 0 : a.match === "fault_code" ? -1 : 1));
  }
  return (await api.get<{ items: SopMatch[] }>(`/machines/${enc(machineId)}/sops`, { query: { fault_code: faultCode ?? undefined } })).items;
}

export async function getMatrix(lineId: string): Promise<Matrix> {
  if (!API_CONFIGURED) {
    await pause(150);
    const m = demo().matrix;
    if (m.line_id !== lineId) return { ...structuredClone(m), line_id: lineId, skills: [], people: [], cells: [], gaps: [], shifts: [] };
    return structuredClone(m);
  }
  return api.get<Matrix>(`/lines/${enc(lineId)}/skills`);
}

export async function addPerson(lineId: string, name: string, shift: string): Promise<Person> {
  if (!API_CONFIGURED) {
    await pause(150);
    const m = demo().matrix;
    const p: Person = { id: `person-${m.people.length + 1}`, line_id: lineId, name, shift: shift.trim().toLowerCase(), role: null, active: true };
    m.people.push(p);
    if (p.shift && !m.shifts.includes(p.shift)) m.shifts = [...m.shifts, p.shift].sort();
    for (const s of m.skills) {
      m.cells.push({ person_id: p.id, skill_key: s.key, level: 0, label: "Aware", proposed_level: null, proposed_label: null,
        reasons: [], evidence: [], confirmed_at: null });
    }
    return structuredClone(p);
  }
  return api.post<Person>(`/lines/${enc(lineId)}/people`, { body: { name, shift } });
}

export async function setPersonActive(personId: string, active: boolean): Promise<Person> {
  if (!API_CONFIGURED) {
    await pause(100);
    const m = demo().matrix;
    const p = m.people.find((q) => q.id === personId);
    if (!p) throw new Error("Person not found");
    if (!active) m.people = m.people.filter((q) => q.id !== personId);
    return structuredClone({ ...p, active });
  }
  return api.patch<Person>(`/skill-people/${enc(personId)}`, { body: { active } });
}

/** A supervisor confirms a level (review:write on the API). Never automatic. */
export async function confirmLevel(lineId: string, personId: string, skillKey: string, level: number, note: string): Promise<Cell> {
  if (!API_CONFIGURED) { await pause(150); throw new Error(OFFLINE_LEVEL); }
  return api.put<Cell>(`/lines/${enc(lineId)}/skills/levels`, { body: { person_id: personId, skill_key: skillKey, level, note: note || null } });
}

function filenameFrom(disposition: string | null, fallback: string): string {
  const m = disposition?.match(/filename="?([^";]+)"?/i);
  return m ? m[1] : fallback;
}

/** Downloads the PDF through the shared client (auth, tenant, request id) and saves it with the server's name. */
export async function downloadPdf(x: Sop, version?: number): Promise<string> {
  if (!API_CONFIGURED) { await pause(100); throw new Error(OFFLINE_PDF); }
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
    timeoutMs: 120_000,
  });
  await client.get(x.pdf_path, { query: { version } });
  const name = filenameFrom(disposition, `${x.kind.toUpperCase()}.pdf`);
  if (blob) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  }
  return name;
}
