/** The server half of brief 237 (signed in): saved views, list extras, bulk batches and my mentions. */
import { api } from "@/lib/api";
import { plant } from "../tickets/server-store";
import type { BulkAction } from "../tickets/bulk";
import { readConfig, type Mention, type TicketView, type ViewConfig } from "./logic";

interface ApiView { id: string; name: string; scope: "personal" | "team"; mine: boolean; config: unknown }
const view = (v: ApiView): TicketView => ({ id: v.id, name: v.name, scope: v.scope, mine: v.mine, config: readConfig(v.config) });
const enc = encodeURIComponent;

export async function listViews(): Promise<TicketView[]> {
  const id = await plant();
  return id ? (await api.get<ApiView[]>(`/plants/${enc(id)}/ticket-views`)).map(view) : [];
}
export async function saveView(name: string, scope: TicketView["scope"], config: ViewConfig): Promise<TicketView> {
  const id = await plant();
  if (!id) throw new Error("Add a plant first.");
  return view(await api.post<ApiView>(`/plants/${enc(id)}/ticket-views`, { body: { name, scope, config } }));
}
export const getView = async (id: string): Promise<TicketView> => view(await api.get<ApiView>(`/ticket-views/${enc(id)}`));
export const deleteView = (id: string) => api.delete(`/ticket-views/${enc(id)}`);

export interface Extra { sla_due_at: string | null; stop: { label: string; href: string | null } | null }

export async function listExtras(): Promise<Map<string, Extra>> {
  const id = await plant();
  const out = new Map<string, Extra>();
  if (!id) return out;
  let cursor: string | undefined;
  for (let page = 0; page < 5; page++) {
    const r = await api.get<{ items: { ticket_id: string; sla_due_at: string | null; stop_label: string | null; stop_href: string | null }[]; next_cursor: string | null }>(
      `/plants/${enc(id)}/ticket-list-extras`, { query: { limit: 500, cursor } });
    for (const x of r.items) out.set(x.ticket_id, { sla_due_at: x.sla_due_at, stop: x.stop_label ? { label: x.stop_label, href: x.stop_href } : null });
    if (!r.next_cursor) break;
    cursor = r.next_cursor;
  }
  return out;
}

export interface BatchResult { batch_id: string; changed: number; skipped: { ticket_id: string; message: string }[] }

/** What each bulk action sends besides the ticket ids. */
function batchValue(a: BulkAction): Record<string, unknown> {
  return a.action === "assign" ? { assignee: a.assignee ? { user_id: a.assignee.id, name: a.assignee.name } : null }
    : a.action === "label" ? { label: a.label }
    : a.action === "due" ? { due_on: a.due_on }
    : a.action === "project" ? { project_id: a.project_id }
    : a.action === "priority" ? { priority: a.priority }
    : { status: a.status, wait_reason: a.wait_reason ?? null, close_reason: a.close_reason ?? null };
}

export async function runBatch(a: BulkAction, ticketIds: string[], yourName: string): Promise<BatchResult> {
  const id = await plant();
  if (!id) throw new Error("Add a plant first.");
  return api.post<BatchResult>(`/plants/${enc(id)}/ticket-batches`, { body: { your_name: yourName, ticket_ids: ticketIds, action: a.action, ...batchValue(a) } });
}
/** The batch as a dry run (brief 261): each ticket before and after, or why it is skipped. Nothing is kept on the server. */
export interface BatchPreview {
  changed: number;
  items: { ticket_id: string; number: number; title: string; before: Record<string, unknown>; after: Record<string, unknown> }[];
  skipped: { ticket_id: string; message: string }[];
}
export async function previewBatch(a: BulkAction, ticketIds: string[], yourName: string): Promise<BatchPreview> {
  const id = await plant();
  if (!id) throw new Error("Add a plant first.");
  return api.post<BatchPreview>(`/plants/${enc(id)}/ticket-batches/preview`, { body: { your_name: yourName, ticket_ids: ticketIds, action: a.action, ...batchValue(a) } });
}
export const undoBatch = (batchId: string, yourName: string) => api.post<BatchResult>(`/ticket-batches/${enc(batchId)}/undo`, { body: { your_name: yourName } });

export async function myMentions(): Promise<Mention[]> {
  const rows = await api.get<{ id: string; ticket_id: string; number: number; title: string; by_name: string; created_at: string }[]>("/me/ticket-mentions");
  return rows.map((m) => ({ id: m.id, ticket_id: m.ticket_id, number: `#${m.number}`, title: m.title, by: m.by_name, at: m.created_at }));
}
