/** Pilot command center calls (brief 306). Platform admins only (scope `admin`). Offline they run on ./mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import { fetchAll } from "@/lib/api/paginate";
import { MOCK_ITEMS, MOCK_PAGES, mockNote } from "./mock";
import type { CommandItem, CommandNote, CommandPage } from "./types";

const enc = encodeURIComponent;
const pause = () => new Promise((r) => setTimeout(r, 150));

function sample(planId: string): CommandPage {
  const p = MOCK_PAGES[planId];
  if (!p) throw new Error("No pilot with that id");
  return p;
}

export async function listPilotCommand(): Promise<CommandItem[]> {
  if (!API_CONFIGURED) { await pause(); return MOCK_ITEMS; }
  return fetchAll<CommandItem>((p, o) => api.get(p, o), "/admin/pilot-command", 50);
}

export async function getPilotCommand(planId: string): Promise<CommandPage> {
  if (!API_CONFIGURED) { await pause(); return sample(planId); }
  return api.get<CommandPage>(`/admin/pilot-command/${enc(planId)}`);
}

export async function getPilotNote(planId: string): Promise<CommandNote> {
  if (!API_CONFIGURED) { await pause(); return mockNote(sample(planId)); }
  return api.get<CommandNote>(`/admin/pilot-command/${enc(planId)}/note`);
}
