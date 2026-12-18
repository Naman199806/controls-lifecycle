/** Weekly review meeting client (brief 241). Offline (no API configured) it runs on an in-memory sample in ./meeting-mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import * as mock from "./meeting-mock";
import type { Capture, Carried, Meeting, MeetingAction, MeetingItem, MeetingSummary, Person, Scope } from "./meeting-types";

const base = (id: string) => `/review-meetings/${encodeURIComponent(id)}`;

export interface OpenArgs { scope: Scope; week?: string | null; authorName: string }

export async function openMeeting({ scope, week, authorName }: OpenArgs): Promise<Meeting> {
  if (!API_CONFIGURED) return mock.open(scope, week ?? null, authorName);
  return api.post<Meeting>("/review-meetings", { body: { scope_kind: scope.kind, scope_ref: scope.ref, plant_id: scope.plantId ?? null, week: week ?? null, author_name: authorName } });
}

export async function getMeeting(id: string): Promise<Meeting> {
  return API_CONFIGURED ? api.get<Meeting>(base(id)) : mock.get(id);
}

export async function setAttendance(id: string, people: Person[]): Promise<Meeting> {
  return API_CONFIGURED ? api.put<Meeting>(`${base(id)}/attendance`, { body: { people } }) : mock.attendance(id, people);
}

export async function startMeeting(id: string): Promise<Meeting> {
  return API_CONFIGURED ? api.post<Meeting>(`${base(id)}/start`) : mock.start(id);
}

export async function closeMeeting(id: string): Promise<Meeting> {
  return API_CONFIGURED ? api.post<Meeting>(`${base(id)}/close`) : mock.close(id);
}

export async function addItem(id: string, title: string, plannedSeconds = 120): Promise<MeetingItem> {
  return API_CONFIGURED ? api.post<MeetingItem>(`${base(id)}/items`, { body: { title, planned_seconds: plannedSeconds } }) : mock.addItem(id, title, plannedSeconds);
}

export async function setOrder(id: string, itemIds: string[]): Promise<MeetingItem[]> {
  return API_CONFIGURED ? api.put<MeetingItem[]>(`${base(id)}/order`, { body: { item_ids: itemIds } }) : mock.order(id, itemIds);
}

export interface ItemPatch { notes?: string; spent_seconds?: number; hidden?: boolean; planned_seconds?: number; title?: string }

export async function patchItem(id: string, itemId: string, patch: ItemPatch): Promise<MeetingItem> {
  return API_CONFIGURED ? api.patch<MeetingItem>(`${base(id)}/items/${encodeURIComponent(itemId)}`, { body: patch }) : mock.patchItem(id, itemId, patch);
}

/** A decision, or an action: the server makes its ticket (owner and due date) in the same step. */
export async function addAction(id: string, c: Capture, owner: Person | null, authorName: string): Promise<MeetingAction> {
  if (!API_CONFIGURED) return mock.addAction(id, c, owner);
  return api.post<MeetingAction>(`${base(id)}/actions`, {
    body: { kind: c.kind, text: c.text, item_id: c.itemId, owner: owner && { id: owner.id, name: owner.name }, due_on: c.due_on || null, author_name: authorName },
  });
}

export async function closeCarried(id: string, actionId: string, outcome: "done" | "late" | "dropped", reason: string): Promise<MeetingAction> {
  return API_CONFIGURED ? api.post<MeetingAction>(`${base(id)}/carried/${encodeURIComponent(actionId)}`, { body: { outcome, reason } }) : mock.closeCarried(id, actionId, outcome, reason);
}

export async function getSummary(id: string): Promise<MeetingSummary> {
  return API_CONFIGURED ? api.get<MeetingSummary>(`${base(id)}/summary`) : mock.summary(id);
}

export async function sendSummary(id: string): Promise<{ sent: boolean; sent_at: string | null }> {
  return API_CONFIGURED ? api.post(`${base(id)}/summary/send`) : mock.send(id);
}

export type { Carried };
