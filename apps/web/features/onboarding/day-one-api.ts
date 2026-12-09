/** Day-one services (brief 118): one upload of the plant's files as they are, and the two things a person confirms
 *  (a machine alias, a failure code). Read-only toward plant systems: nothing is written back to a CMMS. Without an
 *  API (sample mode) the report is the synthetic one in ./day-one-demo and nothing leaves the browser. */
import { api, API_CONFIGURED } from "@/lib/api";
import { DEMO_DAY_ONE } from "./day-one-demo";
import type { Alias, AliasIn, DayOne, FailureCode } from "./day-one-types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

// sample mode: confirming an alias or a code moves it out of the lists, like the API does on the next upload
let demo: DayOne = structuredClone(DEMO_DAY_ONE);

export function resetDayOneDemo() {
  demo = structuredClone(DEMO_DAY_ONE);
}

export async function runDayOne(lineId: string, files: { workOrders?: File | null; spares?: File | null }): Promise<DayOne> {
  if (!API_CONFIGURED) { await pause(300); return structuredClone(demo); }
  const form = new FormData();
  if (files.workOrders) form.append("work_orders", files.workOrders);
  if (files.spares) form.append("spares", files.spares);
  return api.post<DayOne>(`/lines/${enc(lineId)}/day-one`, { form, timeoutMs: 120_000 });
}

/** A person says the CMMS name is this machine; every later upload reuses it. */
export async function saveAlias(lineId: string, body: AliasIn): Promise<Alias | null> {
  if (!API_CONFIGURED) {
    await pause(120);
    const m = demo.machines_review.find((x) => x.raw === body.raw_name);
    demo = { ...demo, machines_review: demo.machines_review.filter((x) => x.raw !== body.raw_name),
      machines_applied: m ? [...demo.machines_applied, { ...m, status: "alias", machine_id: body.machine_id,
        machine: m.candidates.find((c) => c.machine_id === body.machine_id)?.machine ?? body.machine_id, score: 1 }]
        : demo.machines_applied };
    return null;
  }
  return api.post<Alias>(`/lines/${enc(lineId)}/machine-aliases`, { body });
}

/** A person confirms a suggested failure code (optionally their own); only then does it apply. */
export async function confirmCode(id: string, code: string): Promise<FailureCode | null> {
  if (!API_CONFIGURED) {
    await pause(120);
    demo = { ...demo, suggestions: demo.suggestions.filter((s) => s.id !== id) };
    return null;
  }
  return api.post<FailureCode>(`/failure-codes/${enc(id)}/confirm`, { body: { code } });
}
