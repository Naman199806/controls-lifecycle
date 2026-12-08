/** Improvement proposal services. Every money number comes from rules.payback on the API; the web only shows it.
 *  Offline (no API configured) they serve the generated demo proposals (./demo-data) for the demo line, keep
 *  status changes in memory for the session, and refuse to recalculate (the calculator lives on the API). */
import { api, API_CONFIGURED } from "@/lib/api";
import { DEMO_LINE_ID } from "@/features/kpis/demo-data";
import { DEMO_HISTORY, DEMO_PROPOSALS } from "./demo-data";
import { topOpportunity } from "./logic";
import type {
  GenerateResult, PaybackInputs, PaybackResult, Proposal, ProposalPage, ProposalStatus, StatusChange, TopOpportunity,
  ValuePerMinute,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export const OFFLINE_RECALC = "Sample data: recalculating needs the API (the calculator runs there, not in the browser).";

let mock: Proposal[] | null = null;
let mockHistory: Record<string, StatusChange[]> = {};
function demo(): Proposal[] {
  if (!mock) { mock = DEMO_PROPOSALS.map((p) => ({ ...p })); mockHistory = structuredClone(DEMO_HISTORY); }
  return mock;
}
function put(p: Proposal): Proposal {
  mock = demo().map((x) => (x.id === p.id ? p : x));
  return { ...p, history: mockHistory[p.id] ?? [] };
}
function find(id: string): Proposal {
  const p = demo().find((x) => x.id === id);
  if (!p) throw new Error("Proposal not found");
  return p;
}

export async function listProposals(lineId: string, status?: ProposalStatus): Promise<ProposalPage> {
  if (!API_CONFIGURED) {
    await pause(200);
    const items = lineId === DEMO_LINE_ID ? demo().filter((p) => !status || p.status === status) : [];
    return { items, next_cursor: null, calculator_version: DEMO_PROPOSALS[0].calculator_version,
      source: DEMO_PROPOSALS[0].payback.source };
  }
  return api.get<ProposalPage>(`/lines/${enc(lineId)}/proposals`, { query: { status, limit: 200 } });
}

export async function generateProposals(lineId: string, opts: { days: number; maxLosses?: number;
  value?: ValuePerMinute | null; labourRate?: number }): Promise<GenerateResult> {
  if (!API_CONFIGURED) {
    await pause(600);
    const now = new Date().toISOString();
    return { items: [], losses: [], window_start: now, window_end: now,
      ai_status: lineId === DEMO_LINE_ID ? "ok" : "no_losses" };
  }
  return api.post<GenerateResult>(`/lines/${enc(lineId)}/proposals/generate`, {
    body: { days: opts.days, max_losses: opts.maxLosses ?? 3, value: opts.value ?? null,
      labour_rate_per_hour: opts.labourRate ?? 0 },
    timeoutMs: 120_000,
  });
}

export async function getProposal(id: string): Promise<Proposal> {
  if (!API_CONFIGURED) { await pause(100); return put(find(id)); }
  return api.get<Proposal>(`/proposals/${enc(id)}`);
}

export async function updateInputs(id: string, inputs: PaybackInputs): Promise<Proposal> {
  if (!API_CONFIGURED) { await pause(200); throw new Error(OFFLINE_RECALC); }
  return api.put<Proposal>(`/proposals/${enc(id)}/inputs`, { body: inputs });
}

export async function calculatePayback(inputs: PaybackInputs): Promise<PaybackResult> {
  if (!API_CONFIGURED) { await pause(100); throw new Error(OFFLINE_RECALC); }
  return api.post<PaybackResult>("/payback/calculate", { body: inputs });
}

export async function setStatus(id: string, status: ProposalStatus, reason?: string): Promise<Proposal> {
  if (!API_CONFIGURED) {
    await pause(200);
    const p = find(id);
    mockHistory[id] = [...(mockHistory[id] ?? []), { from_status: p.status, to_status: status, reason: reason || null,
      changed_by: null, changed_at: new Date().toISOString() }];
    return put({ ...p, status });
  }
  return api.post<Proposal>(`/proposals/${enc(id)}/status`, { body: { status, reason: reason || null } });
}

export async function createWorkOrder(id: string): Promise<Proposal> {
  if (!API_CONFIGURED) {
    await pause(300);
    const p = find(id);
    return put({ ...p, work_order_id: p.work_order_id ?? `mock-wo-${id.slice(-4)}`,
      work_order_external_id: p.work_order_external_id ?? `PROP-${id.replace(/-/g, "").slice(-10).toUpperCase()}` });
  }
  return api.post<Proposal>(`/proposals/${enc(id)}/work-order`);
}

export async function getTopOpportunity(): Promise<TopOpportunity> {
  if (!API_CONFIGURED) {
    await pause(150);
    const p = topOpportunity(demo());
    return { proposal: p, href: p ? `/lines/${enc(p.line_id)}/proposals#${p.id}` : null };
  }
  return api.get<TopOpportunity>("/proposals/top");
}
