/** ROI calculator services (brief 134). The estimate comes from POST /public/roi (rules.roi) when an API is configured,
 *  and from the tested mirror in ./logic offline. The line's baseline is read from its KPIs and cockpit (read-only).
 *  Nothing here stores anything. */
import { api, API_CONFIGURED, ApiError, createClient } from "@/lib/api";
import { getCockpit } from "@/features/cockpit/api";
import { getLineKpis } from "@/features/kpis/api";
import { baselineFromLine, calculateRoi, RoiInputError } from "./logic";
import type { RoiBaseline, RoiInputs, RoiResult } from "./types";

export const BASELINE_DAYS = 28;

export async function estimateRoi(inputs: RoiInputs): Promise<RoiResult> {
  if (!API_CONFIGURED) {
    try {
      return calculateRoi(inputs);
    } catch (e) {
      if (e instanceof RoiInputError) throw new ApiError("REQUEST_INVALID", e.message, 422, null);
      throw e;
    }
  }
  return api.post<RoiResult>("/public/roi", { body: inputs });
}

/** The line's stops, minutes to fix, repeat share (last 28 days) and its cost per downtime hour. */
export async function loadBaseline(lineId: string): Promise<RoiBaseline | null> {
  const [cockpit, first] = await Promise.all([getCockpit(lineId), getLineKpis(lineId, lineId, BASELINE_DAYS)]);
  const kpis = { ...first, line: { ...first.line, name: cockpit.line || first.line.name } };
  const cost = cockpit.losses?.cost_per_hour ?? null;
  return baselineFromLine(kpis, cost, cockpit.losses?.cost_source || "Line settings");
}

/** The one-page PDF: from the API when configured; offline, the browser's print dialog (Save as PDF). */
export async function downloadRoiPdf(inputs: RoiInputs): Promise<string> {
  if (!API_CONFIGURED) {
    window.print();
    return "print";
  }
  let blob: Blob | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
  });
  await client.post("/public/roi/pdf", { body: inputs });
  if (!blob) throw new ApiError("NOT_FOUND", "Nothing to download", 404, null);
  const name = "racklore-downtime-roi.pdf";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return name;
}
