/** Input checks (brief 153). Read-only toward plant systems: a decision changes only our copy of an export.
 *  Offline (no API configured) the screens run on the API's real answers for synthetic data (sample-*.json). */
import { api, API_CONFIGURED } from "@/lib/api";
import { decideLocally, withDecision } from "./logic";
import { SAMPLE_BEFORE_SAVE, SAMPLE_IMPORT, SAMPLE_IMPORTS, SAMPLE_STOP_MINUTES } from "./mock";
import type {
  InputCheckImportKind, InputChecksDecision, InputChecksDecisionIn, InputChecksImport, InputChecksImportPage,
  InputChecksRequest, InputChecksResult,
} from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
let offlineImport: InputChecksImport = SAMPLE_IMPORT;

const linePath = (lineId: string) => `/lines/${encodeURIComponent(lineId)}/input-checks`;

/** Before saving: the entries a form is about to save. Never blocks; the person decides. */
export async function checkEntries(lineId: string, body: InputChecksRequest): Promise<InputChecksResult> {
  if (!API_CONFIGURED) {
    await pause(150);
    const sample = (body.stops ?? []).some((s) => s.minutes === SAMPLE_STOP_MINUTES);
    const ref = body.stops?.[0]?.ref ?? "stop-1";
    return sample
      ? { ...SAMPLE_BEFORE_SAVE, flags: SAMPLE_BEFORE_SAVE.flags.map((f) => ({ ...f, ref })) }
      : { ...SAMPLE_BEFORE_SAVE, flags: [], checked: (body.stops ?? []).length,
          notes: ["Offline sample: only the sample entry is checked against the rules."] };
  }
  return api.post<InputChecksResult>(linePath(lineId), { body });
}

export async function listImports(lineId: string, cursor?: string): Promise<InputChecksImportPage> {
  if (!API_CONFIGURED) { await pause(150); return SAMPLE_IMPORTS; }
  return api.get<InputChecksImportPage>(`${linePath(lineId)}/imports`, { query: { cursor, limit: 20 } });
}

export async function importFlags(lineId: string, kind: InputCheckImportKind, importId: string): Promise<InputChecksImport> {
  if (!API_CONFIGURED) {
    await pause(200);
    return importId === SAMPLE_IMPORT.import_id ? offlineImport
      : { ...SAMPLE_IMPORT, import_id: importId, kind, flagged: 0, rows: [], checked: 30, notes: [],
          filename: SAMPLE_IMPORTS.items.find((i) => i.import_id === importId)?.filename ?? "import",
          decisions: { undecided: 0, keep: 0, fix: 0, exclude: 0 } };
  }
  return api.get<InputChecksImport>(`${linePath(lineId)}/imports/${kind}/${encodeURIComponent(importId)}`);
}

export async function decide(body: InputChecksDecisionIn): Promise<InputChecksDecision> {
  if (!API_CONFIGURED) {
    await pause(150);
    const row = offlineImport.rows.find((r) => r.record_id === body.record_id);
    if (!row) throw new Error("That row is not in the offline sample.");
    const d = decideLocally(row, body);
    offlineImport = withDecision(offlineImport, d);
    return d;
  }
  return api.post<InputChecksDecision>("/input-checks/decisions", { body });
}
