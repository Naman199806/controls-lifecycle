/** Plan, pilot, quote and referral services (scopes plant:read / plant:write). Offline they run on an in-memory
 *  mock (./mock-plans) over the sample plants. No payment is taken anywhere. */
import { api, API_CONFIGURED, createClient } from "@/lib/api";
import { getPlant, listLines } from "@/features/plants/api";
import { filenameFrom } from "@/features/reports/report-url";
import { buildResultsPdf } from "../impact/results-pdf";
import type { ResultsView } from "../impact/results-view";
import { mockPlans, seedPlans, type MockPlansDb } from "./mock-plans";
import { orderFormPath, quotePdfPath, resultsPdfPath } from "./logic";
import { mockItReview, mockPublicReview } from "./mock-it-review";
import type {
  ItAnswerIn, ItAskIn, ItDecisionIn, ItNotNeededIn, ItQuestionAdmin, ItReviewAdmin, ItReviewPublic, ItSendIn, PilotClock,
  EvidenceIn, PilotStartIn, PlanCriterion, PlanDetail, PlantPlan, Pricing, Quote, QuoteIn, Referral, ReferralIn, SignIn,
} from "./types";

const enc = encodeURIComponent;
export { API_CONFIGURED as PLANS_USE_API };
export const OFFLINE_PDF = "Sample data: the PDFs are made by the API.";

let db: MockPlansDb | null = null;
const mock = () => (db ??= seedPlans());

async function plantInfo(plantId: string) {
  const [plant, lines] = await Promise.all([getPlant(plantId), listLines(plantId)]);
  return { id: plant.id, name: plant.name, lines: lines.map((l) => ({ id: l.id, name: l.name })) };
}

async function planPlant(planId: string) {
  const plan = mock().plans.find((p) => p.id === planId);
  return plantInfo(plan?.plant_id ?? "");
}

export async function getPricing(lines = 1): Promise<Pricing> {
  if (!API_CONFIGURED) return mockPlans.pricing(lines);
  return api.get<Pricing>("/pricing", { query: { lines } });
}

export async function getPlantPlan(plantId: string): Promise<PlantPlan> {
  if (!API_CONFIGURED) return mockPlans.plantPlan(mock(), await plantInfo(plantId));
  return api.get<PlantPlan>(`/plants/${enc(plantId)}/plan`);
}

export async function startPilot(plantId: string, body: PilotStartIn): Promise<PlanDetail> {
  if (!API_CONFIGURED) return mockPlans.startPilot(mock(), await plantInfo(plantId), body);
  return api.post<PlanDetail>(`/plants/${enc(plantId)}/pilot`, { body });
}

export async function getPlan(planId: string): Promise<PlanDetail> {
  if (!API_CONFIGURED) return mockPlans.plan(mock(), await planPlant(planId), planId);
  return api.get<PlanDetail>(`/plans/${enc(planId)}`);
}

/** Brief 184: the Results panel's data (answer, per-day series, fairness checks, stops). Null: the plan has no line. */
export async function getResults(planId: string): Promise<ResultsView | null> {
  if (!API_CONFIGURED) return mockPlans.results(mock(), await planPlant(planId), planId);
  return api.get<ResultsView | null>(`/plans/${enc(planId)}/results`);
}

export async function addEvidence(planId: string, key: string, body: EvidenceIn): Promise<PlanCriterion> {
  if (!API_CONFIGURED) return mockPlans.evidence(mock(), await planPlant(planId), planId, key, body);
  return api.post<PlanCriterion>(`/plans/${enc(planId)}/criteria/${enc(key)}/evidence`, { body });
}

/** A person confirms met (true) or not met (false); null undoes the confirmation. */
export async function confirmCriterion(planId: string, key: string, met: boolean | null): Promise<PlanCriterion> {
  if (!API_CONFIGURED) return mockPlans.confirm(mock(), await planPlant(planId), planId, key, met);
  const path = `/plans/${enc(planId)}/criteria/${enc(key)}/confirm`;
  return met === null ? api.delete<PlanCriterion>(path) : api.post<PlanCriterion>(path, { body: { met } });
}

export async function createQuote(planId: string, body: QuoteIn): Promise<Quote> {
  if (!API_CONFIGURED) return mockPlans.quote(mock(), await planPlant(planId), planId, body);
  return api.post<Quote>(`/plans/${enc(planId)}/quotes`, { body });
}

export async function signQuote(quoteId: string, body: SignIn): Promise<Quote> {
  if (!API_CONFIGURED) return mockPlans.sign(mock(), quoteId, body);
  return api.post<Quote>(`/quotes/${enc(quoteId)}/sign`, { body });
}

export async function setReferral(plantId: string, body: ReferralIn | null): Promise<Referral | null> {
  if (!API_CONFIGURED) return mockPlans.referral(mock(), plantId, body);
  if (body === null) { await api.delete(`/plants/${enc(plantId)}/referral`); return null; }
  return api.put<Referral>(`/plants/${enc(plantId)}/referral`, { body });
}

/** Downloads a PDF through the shared client (auth, tenant and request-id headers) and saves it. */
async function download(path: string, fallbackName: string): Promise<string> {
  if (!API_CONFIGURED) throw new Error(OFFLINE_PDF);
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
  await client.get(path);
  const name = filenameFrom(disposition, fallbackName);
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

/** Offline: a one-page "Sample data" PDF built in the browser (the live app downloads the API's PDF with the chart). */
async function downloadSampleResults(planId: string, cobrand: boolean): Promise<string> {
  const [d, view] = await Promise.all([getPlan(planId), getResults(planId)]);
  if (!view) throw new Error(OFFLINE_PDF);
  const crit = d.criteria.map((c) => ({ label: c.label, target: `${c.target} ${c.unit}`, found: `${c.observed ?? "-"}`,
    confirmed: c.met === null ? "Not yet confirmed" : c.met ? "Met" : "Not met" }));
  const bytes = buildResultsPdf(view, crit, `Free 30-day pilot, ${d.plan.start_date} to ${d.plan.end_date}${cobrand && d.referral ? ` · prepared with ${d.referral.integrator}` : ""}`);
  const name = cobrand ? "pilot-results-cobranded.pdf" : "pilot-results.pdf";
  const url = URL.createObjectURL(new Blob([bytes as BlobPart], { type: "application/pdf" }));
  const a = document.createElement("a");
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return name;
}

export const downloadResults = (planId: string, cobrand = false) =>
  !API_CONFIGURED ? downloadSampleResults(planId, cobrand)
    : download(resultsPdfPath(planId, cobrand), cobrand ? "pilot-results-cobranded.pdf" : "pilot-results.pdf");
export const downloadQuote = (q: Quote) => download(quotePdfPath(q.id), `${q.number}.pdf`);
export const downloadOrderForm = (q: Quote) => download(orderFormPath(q.id), `${q.number}-order-form.pdf`);

/* ---- Brief 116: the pilot clock and the IT review ---- */

export async function getPilotClock(planId: string): Promise<PilotClock> {
  if (!API_CONFIGURED) { await planPlant(planId); return mockItReview.clock(mock(), planId); }
  return api.get<PilotClock>(`/plans/${enc(planId)}/clock`);
}

export async function getItReview(planId: string): Promise<ItReviewAdmin> {
  if (!API_CONFIGURED) { await planPlant(planId); return mockItReview.get(mock(), planId); }
  return api.get<ItReviewAdmin>(`/plans/${enc(planId)}/it-review`);
}

/** Hold the pilot's clock and make the signed link for IT (an older link stops working). */
export async function sendItPack(planId: string, body: ItSendIn): Promise<ItReviewAdmin> {
  if (!API_CONFIGURED) return mockItReview.send(mock(), planId, body);
  return api.post<ItReviewAdmin>(`/plans/${enc(planId)}/it-review/send`, { body });
}

/** The plant says no IT review is needed: recorded with the name given, the clock starts today. */
export async function itReviewNotNeeded(planId: string, body: ItNotNeededIn): Promise<ItReviewAdmin> {
  if (!API_CONFIGURED) return mockItReview.notNeeded(mock(), planId, body);
  return api.post<ItReviewAdmin>(`/plans/${enc(planId)}/it-review/not-needed`, { body });
}

export async function stopItLink(planId: string): Promise<ItReviewAdmin> {
  if (!API_CONFIGURED) return mockItReview.stop(mock(), planId);
  return api.delete<ItReviewAdmin>(`/plans/${enc(planId)}/it-review/link`);
}

export async function answerItQuestion(planId: string, questionId: string, body: ItAnswerIn): Promise<ItQuestionAdmin> {
  if (!API_CONFIGURED) return mockItReview.answer(mock(), planId, questionId, body);
  return api.post<ItQuestionAdmin>(`/plans/${enc(planId)}/it-review/questions/${enc(questionId)}/answer`, { body });
}

/** The reviewer's page: no session, no tenant, no API key. The signed token in the path is the only credential. */
function publicClient() {
  return createClient({ apiKey: "", getAccessToken: async () => null, getTenantId: () => null });
}

export async function getPublicReview(token: string): Promise<ItReviewPublic> {
  if (!API_CONFIGURED) return mockPublicReview.get();
  return publicClient().get<ItReviewPublic>(`/public/it-review/${enc(token)}`);
}

export async function askPublicReview(token: string, body: ItAskIn): Promise<ItReviewPublic> {
  if (!API_CONFIGURED) return mockPublicReview.ask(body);
  return publicClient().post<ItReviewPublic>(`/public/it-review/${enc(token)}/questions`, { body });
}

export async function decidePublicReview(token: string, body: ItDecisionIn): Promise<ItReviewPublic> {
  if (!API_CONFIGURED) return mockPublicReview.decide(body);
  return publicClient().post<ItReviewPublic>(`/public/it-review/${enc(token)}/decision`, { body });
}
