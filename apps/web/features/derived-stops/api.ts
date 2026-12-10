/** Stops found in work orders. Read-only toward the CMMS: we read an export, never write back.
 *  Offline (no API configured) the screen runs on the API's real answer for the synthetic sample. */
import { api, API_CONFIGURED } from "@/lib/api";
import { confirmLocally, optionFields } from "./logic";
import { MOCK_FOUND } from "./mock";
import type { DerivedStopsConfirmed, DerivedStopsFound, DerivedStopsOptions } from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

function form(file: File, o: DerivedStopsOptions, extra: Record<string, string> = {}): FormData {
  const f = new FormData();
  f.append("file", file);
  for (const [k, v] of Object.entries({ ...optionFields(o), ...extra })) f.append(k, v);
  return f;
}

export async function findDerivedStops(file: File, o: DerivedStopsOptions): Promise<DerivedStopsFound> {
  if (!API_CONFIGURED) { await pause(300); return MOCK_FOUND; }
  return api.post<DerivedStopsFound>("/derived-stops/find", { form: form(file, o) });
}

/** The server re-runs the rules on the same file and applies the exclusions; nothing the browser sends back
 *  about the stops themselves is trusted. */
export async function confirmDerivedStops(
  file: File, o: DerivedStopsOptions, excluded: Set<string>, reviewedBy: string, found: DerivedStopsFound,
): Promise<DerivedStopsConfirmed> {
  if (!API_CONFIGURED) { await pause(300); return confirmLocally(found, excluded, reviewedBy); }
  return api.post<DerivedStopsConfirmed>("/derived-stops/confirm", {
    form: form(file, o, { excluded_refs: JSON.stringify([...excluded]), reviewed_by: reviewedBy.trim() }),
  });
}
