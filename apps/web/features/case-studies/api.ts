/** Case studies (scopes plant:read / plant:write; the approval link needs no login). Offline they run on an in-memory
 *  mock (./mock-case-studies) with synthetic demo data that can never be published. */
import { api, API_CONFIGURED, createClient } from "@/lib/api";
import { mockCaseStudies, seedCaseStudies, type MockCaseStudiesDb } from "./mock-case-studies";
import type {
  CaseStudies, CaseStudy, CaseStudyAnswer, CaseStudyApprovalView, CaseStudyApprove, CaseStudyCreate, CaseStudyPatch,
  CaseStudyPreview, CaseStudySent,
} from "./types";

const enc = encodeURIComponent;
export { API_CONFIGURED as CASE_STUDIES_USE_API };

let db: MockCaseStudiesDb | null = null;
const mock = () => (db ??= seedCaseStudies());

export async function getCaseStudies(): Promise<CaseStudies> {
  if (!API_CONFIGURED) return mockCaseStudies.page(mock());
  return api.get<CaseStudies>("/case-studies");
}

export async function previewCaseStudy(planId: string): Promise<CaseStudyPreview> {
  if (!API_CONFIGURED) return mockCaseStudies.preview(mock(), planId);
  return api.get<CaseStudyPreview>(`/plans/${enc(planId)}/case-study/preview`);
}

export async function createCaseStudy(planId: string, body: CaseStudyCreate): Promise<CaseStudy> {
  if (!API_CONFIGURED) return mockCaseStudies.create(mock(), planId, body);
  return api.post<CaseStudy>(`/plans/${enc(planId)}/case-studies`, { body });
}

export async function patchCaseStudy(id: string, body: CaseStudyPatch): Promise<CaseStudy> {
  if (!API_CONFIGURED) return mockCaseStudies.patch(mock(), id, body);
  return api.patch<CaseStudy>(`/case-studies/${enc(id)}`, { body });
}

export async function sendCaseStudy(id: string, contactName: string, contactEmail: string | null): Promise<CaseStudySent> {
  if (!API_CONFIGURED) return mockCaseStudies.send(mock(), id, contactName, contactEmail);
  return api.post<CaseStudySent>(`/case-studies/${enc(id)}/send`, { body: { contact_name: contactName, contact_email: contactEmail } });
}

export async function moveCaseStudy(id: string, step: "publish" | "withdraw"): Promise<CaseStudy> {
  if (!API_CONFIGURED) return step === "publish" ? mockCaseStudies.publish(mock(), id) : mockCaseStudies.withdraw(mock(), id);
  return api.post<CaseStudy>(`/case-studies/${enc(id)}/${step}`);
}

/** Download the one-page PDF. False offline (there is no PDF renderer without the API). */
export async function downloadCaseStudyPdf(id: string): Promise<boolean> {
  if (!API_CONFIGURED) return false;
  let blob: Blob | null = null;
  // The shared client parses JSON; hand it a stub body on success and keep the PDF bytes here.
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
  });
  await client.get(`/case-studies/${enc(id)}/pdf`);
  if (!blob) return false;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `case-study-${id.slice(0, 8)}.pdf`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return true;
}

export async function getApproval(token: string): Promise<CaseStudyApprovalView> {
  if (!API_CONFIGURED) return mockCaseStudies.view(mock(), token);
  return api.get<CaseStudyApprovalView>(`/public/case-study-approvals/${enc(token)}`);
}

export async function approveCaseStudy(token: string, body: CaseStudyApprove): Promise<CaseStudyAnswer> {
  if (!API_CONFIGURED) return mockCaseStudies.approve(mock(), token, body);
  return api.post<CaseStudyAnswer>(`/public/case-study-approvals/${enc(token)}/approve`, { body });
}

export async function requestCaseStudyChanges(token: string, approverName: string, note: string): Promise<CaseStudyAnswer> {
  if (!API_CONFIGURED) return mockCaseStudies.requestChanges(mock(), token, approverName, note);
  return api.post<CaseStudyAnswer>(`/public/case-study-approvals/${enc(token)}/request-changes`,
    { body: { approver_name: approverName, note } });
}
