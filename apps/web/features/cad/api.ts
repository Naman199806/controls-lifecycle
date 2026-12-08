/** CAD part services. Parameters are checked and geometry is built on the API (cad package, worker): the web
 *  only shows results. Offline (no API configured) they serve the generated demo data (./demo-data): templates,
 *  three demo parts with GLB previews, a sample AI suggestion and each template's default checks. Edits that
 *  need the checks or a build say so instead of pretending. */
import { api, API_CONFIGURED, ApiError, createClient } from "@/lib/api";
import { DEMO_DEFAULT_CHECKS, DEMO_GLB, DEMO_PARTS, DEMO_SUGGESTION, DEMO_TEMPLATES } from "./demo-data";
import { sameParams } from "./logic";
import type {
  CadPart, CheckResult, FileKind, PartCreate, PartPage, Params, SuggestResult, TemplateKey, TemplateList,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export const OFFLINE_CHECKS = "Sample data: the DFM checks and the geometry run on the API, so edits are not checked here.";

let mock: CadPart[] | null = null;
function demo(): CadPart[] {
  if (!mock) mock = DEMO_PARTS.map((p) => structuredClone(p));
  return mock;
}
function find(id: string): CadPart {
  const p = demo().find((x) => x.id === id);
  if (!p) throw new ApiError("STORE_NOT_FOUND", "CAD part not found", 404, null);
  return p;
}
function offline(): never {
  throw new ApiError("OFFLINE", OFFLINE_CHECKS, 0, null);
}

export async function listTemplates(): Promise<TemplateList> {
  if (!API_CONFIGURED) { await pause(150); return DEMO_TEMPLATES; }
  return api.get<TemplateList>("/cad/templates");
}

export async function checkParameters(template: TemplateKey, parameters: Params): Promise<CheckResult> {
  if (!API_CONFIGURED) {
    await pause(120);
    const d = DEMO_DEFAULT_CHECKS[template];
    if (d && sameParams({ ...d.parameters, ...parameters }, d.parameters)) return d;
    const part = demo().find((p) => p.template === template && sameParams(p.parameters, { ...p.parameters, ...parameters }));
    if (part) return { template, parameters: part.parameters, checks: part.checks, passed: part.checks_passed,
      checks_version: part.checks_version, notes: part.notes, dimensions: part.dimensions };
    if (DEMO_SUGGESTION.result && template === DEMO_SUGGESTION.template
      && sameParams({ ...DEMO_SUGGESTION.result.parameters, ...parameters }, DEMO_SUGGESTION.result.parameters)) {
      return DEMO_SUGGESTION.result;
    }
    offline();
  }
  return api.post<CheckResult>("/cad/check", { body: { template, parameters } });
}

export async function suggestParameters(body: { request: string; template?: TemplateKey | null;
  proposal_id?: string | null }): Promise<SuggestResult> {
  if (!API_CONFIGURED) {
    await pause(700);
    if (body.template && body.template !== DEMO_SUGGESTION.template) {
      return { ...DEMO_SUGGESTION, ai_status: "ok", template: body.template, values: [], dropped: [],
        template_reason: "", message: "Sample data: the sample suggestion is for a sensor bracket.",
        result: DEMO_DEFAULT_CHECKS[body.template] ?? null };
    }
    return DEMO_SUGGESTION;
  }
  return api.post<SuggestResult>("/cad/suggest", { body, timeoutMs: 60_000 });
}

export async function listParts(opts: { proposalId?: string } = {}): Promise<PartPage> {
  if (!API_CONFIGURED) {
    await pause(200);
    const items = demo().filter((p) => !opts.proposalId || p.proposal_id === opts.proposalId);
    return { items: [...items].reverse(), next_cursor: null };
  }
  const page = await api.get<PartPage>("/cad/parts", { query: { proposal_id: opts.proposalId, limit: 200 } });
  return { ...page, items: [...page.items].reverse() };     // newest first on screen
}

export async function getPart(id: string): Promise<CadPart> {
  if (!API_CONFIGURED) { await pause(120); return structuredClone(find(id)); }
  return api.get<CadPart>(`/cad/parts/${enc(id)}`);
}

export async function createPart(body: PartCreate): Promise<CadPart> {
  if (!API_CONFIGURED) { await pause(200); offline(); }
  return api.post<CadPart>("/cad/parts", { body });
}

export async function updatePart(id: string, body: { title: string; parameters: Params }): Promise<CadPart> {
  if (!API_CONFIGURED) {
    await pause(150);
    const p = find(id);
    if (sameParams(p.parameters, { ...p.parameters, ...body.parameters })) {
      if (p.status !== "draft") throw new ApiError("STORE_INVALID_TRANSITION", "An approved part cannot change", 409, null);
      p.title = body.title;
      return structuredClone(p);
    }
    offline();
  }
  return api.put<CadPart>(`/cad/parts/${enc(id)}`, { body });
}

export async function buildPart(id: string): Promise<{ job_id: string; state: string }> {
  if (!API_CONFIGURED) { await pause(150); offline(); }
  return api.post<{ job_id: string; state: string }>(`/cad/parts/${enc(id)}/build`);
}

export async function approvePart(id: string, note: string): Promise<CadPart> {
  if (!API_CONFIGURED) {
    await pause(300);
    const p = find(id);
    if (!p.can_approve) throw new ApiError("STORE_INVALID_TRANSITION", p.approve_blockers.join("; "), 409, null);
    Object.assign(p, { status: "approved", can_approve: false, approve_blockers: ["Already approved"],
      approved_at: new Date().toISOString(), approval_note: note || null });
    return structuredClone(p);
  }
  return api.post<CadPart>(`/cad/parts/${enc(id)}/approve`, { body: { confirm: true, note: note || null } });
}

/** Poll a part until its build leaves "queued" (bounded). */
export async function waitForBuild(id: string, opts: { signal?: AbortSignal; timeoutMs?: number } = {}): Promise<CadPart> {
  const until = Date.now() + (opts.timeoutMs ?? 180_000);
  let p = await getPart(id);
  while (p.build.state === "queued" && Date.now() < until && !opts.signal?.aborted) {
    await pause(1500);
    p = await getPart(id);
  }
  return p;
}

function b64ToBuffer(b64: string): ArrayBuffer {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out.buffer;
}

/** File bytes through the shared client (auth, tenant and request id headers), like the report export. */
async function fetchFile(id: string, kind: FileKind): Promise<{ blob: Blob; name: string }> {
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
    timeoutMs: 60_000,
  });
  await client.get(`/cad/parts/${enc(id)}/files/${kind}`);
  const name = /filename="([^"]+)"/.exec(disposition ?? "")?.[1] ?? `part.${kind}`;
  if (!blob) throw new ApiError("NOT_FOUND", "File not found", 404, null);
  return { blob, name };
}

export async function loadPreview(id: string): Promise<ArrayBuffer | null> {
  if (!API_CONFIGURED) { await pause(100); return DEMO_GLB[id] ? b64ToBuffer(DEMO_GLB[id]) : null; }
  const { blob } = await fetchFile(id, "glb");
  return blob.arrayBuffer();
}

export async function downloadFile(id: string, kind: FileKind): Promise<string> {
  if (!API_CONFIGURED) { await pause(100); throw new ApiError("OFFLINE", "Sample data: files are built and served by the API.", 0, null); }
  const { blob, name } = await fetchFile(id, kind);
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
