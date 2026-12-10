/** SOP from a proven fix (brief 158). The rule runs on the API; the web lists what it found and asks it to draft.
 *  Offline (no API configured) it serves sample candidates and opens the sample SOP draft. Read-only toward the
 *  plant: nothing here writes to a PLC, MES or CMMS, and a draft is never published from here. */
import { api, API_CONFIGURED } from "@/lib/api";
import { DEMO_CANDIDATES, DEMO_DRAFT_HREF } from "./demo-data";
import type { Candidate, CandidateList, DraftOut } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export const OFFLINE_DRAFT = "Sample data: the API drafts the SOP from the fixes. This opens the sample draft.";

function demo(filter: (c: Candidate) => boolean): CandidateList {
  const all = structuredClone(DEMO_CANDIDATES);
  return { ...all, items: all.items.filter(filter) };
}

/** Line main: every machine's candidates on the line. */
export async function lineCandidates(lineId: string): Promise<CandidateList> {
  if (!API_CONFIGURED) { await pause(150); return demo((c) => c.line_id === lineId); }
  return api.get<CandidateList>(`/lines/${enc(lineId)}/sop-candidates`);
}

/** One machine's Line main entry. */
export async function machineCandidates(machineId: string): Promise<CandidateList> {
  if (!API_CONFIGURED) { await pause(150); return demo((c) => c.machine_id === machineId); }
  return api.get<CandidateList>(`/machines/${enc(machineId)}/sop-candidates`);
}

/** "Make this an SOP": the API re-checks the rule, drafts (LOTO first, every step cited) and stores a DRAFT. */
export async function draftFromFix(c: Pick<Candidate, "machine_id" | "fault_code" | "line_id">): Promise<DraftOut & { offline?: string }> {
  if (!API_CONFIGURED) {
    await pause(500);
    return { sop_id: "sop-cups", line_id: c.line_id ?? "line-a1", machine_id: c.machine_id, fault_code: c.fault_code,
      title: "Sample SOP draft", status: "draft", href: DEMO_DRAFT_HREF, ai_status: "skipped", message: OFFLINE_DRAFT,
      label: "", steps: 0, cited_fixes: 0, dropped: 0, has_loto: false, manual_pages: 0, offline: OFFLINE_DRAFT };
  }
  return api.post<DraftOut>(`/machines/${enc(c.machine_id)}/sop-candidates/draft`,
    { body: { fault_code: c.fault_code }, timeoutMs: 120_000 });
}
