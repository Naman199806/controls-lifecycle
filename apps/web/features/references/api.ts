/** Reference stories, reference calls and the design-partner program (scopes plant:read / plant:write; ai:use lets
 *  the AI word a draft). Offline they run on an in-memory mock (./mock-references) with synthetic data. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockReferences, seedReferences, type MockReferencesDb } from "./mock-references";
import type { ReferenceCall, ReferenceCallIn, References, Story, StoryDraft, StoryPatch } from "./types";

const enc = encodeURIComponent;
export { API_CONFIGURED as REFERENCES_USE_API };

let db: MockReferencesDb | null = null;
const mock = () => (db ??= seedReferences());

export async function getReferences(): Promise<References> {
  if (!API_CONFIGURED) return mockReferences.page(mock());
  return api.get<References>("/references");
}

export async function draftStory(planId: string): Promise<StoryDraft> {
  if (!API_CONFIGURED) return mockReferences.draft(mock(), planId);
  return api.post<StoryDraft>(`/plans/${enc(planId)}/reference-story`);
}

export async function patchStory(id: string, body: StoryPatch): Promise<Story> {
  if (!API_CONFIGURED) return mockReferences.patch(mock(), id, body);
  return api.patch<Story>(`/reference-stories/${enc(id)}`, { body });
}

type Step = "submit" | "send-back" | "withdraw";
export async function moveStory(id: string, step: Step): Promise<Story> {
  if (!API_CONFIGURED) {
    const m = mock();
    return step === "submit" ? mockReferences.submit(m, id) : step === "send-back" ? mockReferences.sendBack(m, id) : mockReferences.withdraw(m, id);
  }
  return api.post<Story>(`/reference-stories/${enc(id)}/${step}`);
}

export async function approveStory(id: string, approvedByName: string): Promise<Story> {
  if (!API_CONFIGURED) return mockReferences.approve(mock(), id, approvedByName);
  return api.post<Story>(`/reference-stories/${enc(id)}/approve`, { body: { approved_by_name: approvedByName } });
}

export async function setReferenceCall(body: ReferenceCallIn): Promise<ReferenceCall> {
  if (!API_CONFIGURED) return mockReferences.setCall(mock(), body);
  return api.put<ReferenceCall>("/references/call", { body });
}

export async function setReferenceCallStatus(status: ReferenceCall["status"]): Promise<ReferenceCall> {
  if (!API_CONFIGURED) return mockReferences.callStatus(mock(), status);
  return api.post<ReferenceCall>("/references/call/status", { body: { status } });
}
