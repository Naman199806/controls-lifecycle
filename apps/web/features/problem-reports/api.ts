/** Problem-solving report services. Every check (ready for review, evidence, recurrence) comes from rules.problem_solving
 *  on the API; the web only shows it. Offline (no API configured) they serve the generated demo reports (./demo-data),
 *  keep edits in memory for the session, keep the last API-computed check (it cannot be rerun in the browser) and
 *  refuse PDF export. */
import { api, API_CONFIGURED, createClient } from "@/lib/api";
import {
  DEMO_APPROVED_3D, DEMO_DRAFT_8D, DEMO_INCIDENTS, DEMO_REVIEW_8D, DEMO_SUGGESTIONS, DEMO_WORKING_8D,
} from "./demo-data";
import type { Content } from "./logic";
import type {
  ConfirmedCause, DemoIncident, LineProblemSolving, ProblemReport, ReportKind, ReportStatus, SuggestResult,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export const OFFLINE_CHECK = "Sample data: the checks run on the API, so they show the last result, not your edits.";
export const OFFLINE_PDF = "Sample data: the PDF is made on the API. Connect the app to an API to export.";

/** Offline: the draft is listed for the demo incident; "~working" and "~review" open the same 8D further along. */
export const DEMO_STATES: Record<string, ProblemReport> = {
  [DEMO_DRAFT_8D.id]: DEMO_DRAFT_8D,
  [`${DEMO_DRAFT_8D.id}~working`]: { ...DEMO_WORKING_8D, id: `${DEMO_DRAFT_8D.id}~working` },
  [`${DEMO_DRAFT_8D.id}~review`]: { ...DEMO_REVIEW_8D, id: `${DEMO_DRAFT_8D.id}~review` },
  [DEMO_APPROVED_3D.id]: DEMO_APPROVED_3D,
};
const EMPTY_INCIDENT: DemoIncident = {
  id: "inc-pal-3", title: "Palletizer stops on light-curtain fault", machine_id: "mach-pal", machine_name: "Palletizing robot",
  line_id: "line-a1", line_name: "Pack line 4", fault_code: "S-210", started_at: "2026-12-06T14:05:00+00:00",
};

let mock: Record<string, ProblemReport> | null = null;
function demo(): Record<string, ProblemReport> {
  if (!mock) mock = structuredClone(DEMO_STATES);
  return mock;
}
function find(id: string): ProblemReport {
  const r = demo()[id];
  if (!r) throw new Error("Problem report not found");
  return r;
}
function put(r: ProblemReport): ProblemReport {
  demo()[r.id] = r;
  return structuredClone(r);
}

export async function getIncidentHeader(incidentId: string): Promise<DemoIncident> {
  if (!API_CONFIGURED) {
    await pause(100);
    const inc = DEMO_INCIDENTS[incidentId] ?? (incidentId === EMPTY_INCIDENT.id ? EMPTY_INCIDENT : null);
    if (!inc) throw new Error("Incident not found");
    return inc;
  }
  // brief 88's endpoint; only the contract fields are read
  const i = await api.get<Record<string, unknown>>(`/incidents/${enc(incidentId)}`);
  const str = (k: string) => (typeof i[k] === "string" ? (i[k] as string) : null);
  return { id: incidentId, title: str("title") ?? "Incident", machine_id: str("machine_id"),
    machine_name: str("machine_name"), line_id: str("line_id"), line_name: str("line_name"),
    fault_code: str("fault_code"), started_at: str("started_at") ?? "" };
}

export async function listReports(incidentId: string): Promise<ProblemReport[]> {
  if (!API_CONFIGURED) {
    await pause(150);
    return Object.entries(demo()).filter(([k, r]) => !k.includes("~") && r.incident_id === incidentId).map(([, r]) => r);
  }
  return (await api.get<{ items: ProblemReport[] }>(`/incidents/${enc(incidentId)}/reports`)).items;
}

export async function getReport(id: string): Promise<ProblemReport> {
  if (!API_CONFIGURED) { await pause(100); return structuredClone(find(id)); }
  return api.get<ProblemReport>(`/problem-reports/${enc(id)}`);
}

export async function createReport(incidentId: string, kind: ReportKind, draft: boolean): Promise<ProblemReport> {
  if (!API_CONFIGURED) {
    await pause(500);
    const template = kind === "8d" ? DEMO_DRAFT_8D : DEMO_APPROVED_3D;
    const r: ProblemReport = structuredClone({ ...template, id: `${incidentId}-${kind}`, incident_id: incidentId,
      status: "draft", version: 1, approved_by: null, approved_at: null,
      share_path: `/incidents/${incidentId}/report?id=${incidentId}-${kind}` });
    if (!draft) r.draft = { ...r.draft, ai_status: "skipped", fields: {}, dropped: [] };
    return put(r);
  }
  return api.post<ProblemReport>(`/incidents/${enc(incidentId)}/reports`, { body: { kind, draft }, timeoutMs: 120_000 });
}

export async function saveReport(id: string, c: Content): Promise<ProblemReport> {
  if (!API_CONFIGURED) {
    await pause(200);
    const r = find(id);
    if (r.status !== "draft") throw new Error("A report in review or approved cannot be edited; reopen it as a draft.");
    return put({ ...r, title: c.title, disciplines: structuredClone(c.disciplines), rca: structuredClone(c.rca),
      updated_at: new Date().toISOString() });
  }
  return api.put<ProblemReport>(`/problem-reports/${enc(id)}`, { body: { title: c.title, disciplines: c.disciplines, rca: c.rca } });
}

export async function recheck(id: string, windowDays: number): Promise<ProblemReport> {
  if (!API_CONFIGURED) { await pause(150); return structuredClone(find(id)); }
  return api.post<ProblemReport>(`/problem-reports/${enc(id)}/check`, { body: { window_days: windowDays } });
}

export async function setReportStatus(id: string, to: ReportStatus, reason?: string): Promise<ProblemReport> {
  if (!API_CONFIGURED) {
    await pause(250);
    const r = find(id);
    if (to !== "draft" && !r.check.ready) {
      throw new Error("Not ready for review: " + r.check.issues.filter((i) => i.blocking).map((i) => i.message).join("; "));
    }
    const now = new Date().toISOString();
    const version = r.status === "approved" && to === "draft" ? r.version + 1 : r.version;
    const history = [...(r.history ?? []), { version, from_status: r.status, to_status: to, reason: reason ?? null,
      changed_by: "you", changed_at: now }];
    return put({ ...r, status: to, version, history, approved_by: to === "approved" ? "you" : null,
      approved_at: to === "approved" ? now : null });
  }
  return api.post<ProblemReport>(`/problem-reports/${enc(id)}/status`, { body: { status: to, reason: reason || null } });
}

export async function suggestCauses(id: string): Promise<SuggestResult> {
  if (!API_CONFIGURED) { await pause(700); return structuredClone(DEMO_SUGGESTIONS); }
  return api.post<SuggestResult>(`/problem-reports/${enc(id)}/suggest-causes`, { timeoutMs: 120_000 });
}

export async function getConfirmedKnowledge(machineId: string, faultCode?: string | null): Promise<ConfirmedCause[]> {
  if (!API_CONFIGURED) {
    await pause(100);
    return machineId === "mach-pal" ? structuredClone(DEMO_SUGGESTIONS.confirmed) : [];
  }
  return (await api.get<{ items: ConfirmedCause[] }>(`/machines/${enc(machineId)}/confirmed-knowledge`,
    { query: { fault_code: faultCode ?? undefined } })).items;
}

export async function getLineProblemSolving(lineId: string): Promise<LineProblemSolving> {
  if (!API_CONFIGURED) {
    await pause(100);
    const r = DEMO_REVIEW_8D;
    if (lineId !== r.line_id) return { open_long_term_actions: [], recurrences: [], counts: { draft: 0, in_review: 0, approved: 0 } };
    const acts = Object.values(r.disciplines).flatMap((d) => d.actions)
      .filter((a) => a.term === "long" && a.status === "open");
    return {
      open_long_term_actions: acts.map((a) => ({ report_id: r.id, report_title: r.title, kind: r.kind,
        report_href: r.share_path, id: a.id, title: a.title, action_kind: a.kind, owner: a.owner, due_on: a.due_on,
        proposal_id: a.proposal_id ?? null, part_ids: a.part_ids })),
      recurrences: [{ report_id: r.id, title: r.title, kind: r.kind, message: r.recurrence?.message ?? "",
        suggest_kind: null, href: r.share_path }],
      counts: { draft: 0, in_review: 1, approved: 1 },
    };
  }
  return api.get<LineProblemSolving>(`/lines/${enc(lineId)}/problem-solving`);
}

function filenameFrom(disposition: string | null, fallback: string): string {
  const m = disposition?.match(/filename="?([^";]+)"?/i);
  return m ? m[1] : fallback;
}

/** Downloads the PDF through the shared client (auth, tenant, request id) and saves it with the server's name. */
export async function downloadPdf(r: ProblemReport, version?: number): Promise<string> {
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
  await client.get(r.pdf_path, { query: { version } });
  const name = filenameFrom(disposition, `${r.kind.toUpperCase()}-report.pdf`);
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
