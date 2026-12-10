/** Job brief and job summary services (brief 155). The API picks the records (a fixed rule), checks every line and
 *  files a summary to line main only after a person confirms it; the web only shows and sends. Offline (no API
 *  configured) the same calls run against ./mock. Read-only toward the plant. */
import { api, API_CONFIGURED } from "@/lib/api";
import * as mock from "./mock";
import type { JobBrief, JobLanguage, JobSummary, JobSummaryConfirmBody, JobSummaryDraftResult, JobSummaryView } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function getJobBrief(stop: { incidentId?: string; workOrderId?: string }, language: JobLanguage): Promise<JobBrief> {
  if (!API_CONFIGURED) { await pause(200); return mock.mockBrief(stop.incidentId ?? stop.workOrderId ?? "", language); }
  const path = stop.incidentId ? `/incidents/${enc(stop.incidentId)}/job-brief` : `/work-orders/${enc(stop.workOrderId ?? "")}/job-brief`;
  return api.get<JobBrief>(path, { query: { language }, timeoutMs: 60_000 });
}

/** ``closed`` is the page's own view of the stop, used offline only (the API reads the stop itself). */
export async function getJobSummary(incidentId: string, closed?: boolean): Promise<JobSummaryView> {
  if (!API_CONFIGURED) {
    await pause(120);
    if (closed) mock.markClosed(incidentId);
    return mock.mockSummaryView(incidentId);
  }
  return api.get<JobSummaryView>(`/incidents/${enc(incidentId)}/job-summary`);
}

export async function draftJobSummary(incidentId: string, language: JobLanguage): Promise<JobSummaryDraftResult> {
  if (!API_CONFIGURED) { await pause(500); return mock.mockDraft(incidentId, language); }
  return api.post<JobSummaryDraftResult>(`/incidents/${enc(incidentId)}/job-summary/draft`, { body: { language }, timeoutMs: 90_000 });
}

export async function confirmJobSummary(summaryId: string, body: JobSummaryConfirmBody): Promise<JobSummary> {
  if (!API_CONFIGURED) { await pause(250); return mock.mockConfirm(summaryId, body); }
  return api.post<JobSummary>(`/job-summaries/${enc(summaryId)}/confirm`, { body });
}
