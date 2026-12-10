/** /onboard services (brief 107). Files go through the existing importers (machine ingest, manuals, storeroom,
 *  work orders); the pilot endpoints only read what they stored. Read-only toward plant systems. Without an API
 *  (sample mode) everything runs on the synthetic data in ./pilot-demo and nothing leaves the browser. */
import { api, ApiError, API_CONFIGURED, createClient } from "@/lib/api";
import { createMachine, createStoreroom, ingestIntoMachine, listMachines, listStorerooms } from "@/features/plants/api";
import { uploadManual } from "@/features/manuals/api";
import { importWorkOrders } from "@/features/work-orders/api";
import { DEMO_HEALTH, DEMO_LAYOUT, DEMO_ONBOARDING, DEMO_QUEUE, DEMO_TRACKER } from "./pilot-demo";
import type {
  CardKey, LineHealth, Onboarding, Pilot, PilotIn, PilotLayout, PilotResult, ResultIn, ReviewQueue, Tracker,
} from "./pilot-types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
export const SAMPLE_NOTE = "Sample data: files are not read in sample mode; the report shows a synthetic line.";

// sample mode: one in-memory pilot the page can change (start, confirm results)
let demo = structuredClone({ onboarding: DEMO_ONBOARDING, tracker: DEMO_TRACKER });

export function resetDemo() {
  demo = structuredClone({ onboarding: DEMO_ONBOARDING, tracker: DEMO_TRACKER });
}

export async function getLayout(): Promise<PilotLayout> {
  if (!API_CONFIGURED) { await pause(80); return DEMO_LAYOUT; }
  return api.get<PilotLayout>("/pilot/layout");
}

export async function getOnboarding(lineId: string): Promise<Onboarding> {
  if (!API_CONFIGURED) { await pause(120); return structuredClone(demo.onboarding); }
  return api.get<Onboarding>(`/lines/${enc(lineId)}/onboarding`);
}

export async function startPilot(lineId: string, body: PilotIn): Promise<Pilot> {
  if (!API_CONFIGURED) {
    await pause(150);
    const p: Pilot = { ...demo.tracker.pilot, ...body, start_date: body.start_date ?? demo.tracker.pilot.start_date };
    demo.onboarding = { ...demo.onboarding, pilot: p, cost_per_hour: p.cost_per_hour, cost_source: p.cost_source,
      cost_is_default: false };
    demo.tracker = { ...demo.tracker, pilot: p };
    return p;
  }
  return api.post<Pilot>(`/lines/${enc(lineId)}/pilot`, { body });
}

export async function updatePilot(pilotId: string, body: Partial<PilotIn>): Promise<Pilot> {
  if (!API_CONFIGURED) {
    await pause(120);
    const p = { ...demo.tracker.pilot, ...body };
    demo.tracker = { ...demo.tracker, pilot: p };
    demo.onboarding = { ...demo.onboarding, pilot: p, cost_per_hour: p.cost_per_hour, cost_source: p.cost_source };
    return p;
  }
  return api.patch<Pilot>(`/pilots/${enc(pilotId)}`, { body });
}

export async function getReviewQueue(lineId: string): Promise<ReviewQueue> {
  if (!API_CONFIGURED) { await pause(120); return DEMO_QUEUE; }
  return api.get<ReviewQueue>(`/lines/${enc(lineId)}/review-queue`);
}

export async function getHealth(lineId: string): Promise<LineHealth> {
  if (!API_CONFIGURED) { await pause(150); return DEMO_HEALTH; }
  return api.get<LineHealth>(`/lines/${enc(lineId)}/health`, { query: { format: "json" } });
}

export async function getTracker(pilotId: string): Promise<Tracker> {
  if (!API_CONFIGURED) { await pause(120); return structuredClone(demo.tracker); }
  return api.get<Tracker>(`/pilots/${enc(pilotId)}/tracker`);
}

export async function addResult(pilotId: string, body: ResultIn): Promise<PilotResult> {
  if (!API_CONFIGURED) {
    await pause(120);
    const r: PilotResult = { id: `r${demo.tracker.results.length + 1}`, pilot_id: pilotId, ...body,
      created_at: new Date().toISOString(), confirmed: false, confirmed_by: null, confirmed_at: null };
    demo.tracker = { ...demo.tracker, results: [...demo.tracker.results, r], waiting: demo.tracker.waiting + 1 };
    return r;
  }
  return api.post<PilotResult>(`/pilots/${enc(pilotId)}/results`, { body });
}

/** A person confirms the result; only then does it count in the pilot report. */
export async function confirmResult(resultId: string): Promise<PilotResult> {
  if (!API_CONFIGURED) {
    await pause(120);
    const results = demo.tracker.results.map((r) => r.id === resultId
      ? { ...r, confirmed: true, confirmed_by: "you", confirmed_at: new Date().toISOString() } : r);
    const confirmed = results.filter((r) => r.confirmed).length;
    demo.tracker = { ...demo.tracker, results, confirmed, waiting: results.length - confirmed };
    return results.find((r) => r.id === resultId)!;
  }
  return api.post<PilotResult>(`/pilot-results/${enc(resultId)}/confirm`);
}

export async function withdrawResult(resultId: string): Promise<void> {
  if (!API_CONFIGURED) {
    const results = demo.tracker.results.filter((r) => r.id !== resultId);
    demo.tracker = { ...demo.tracker, results, waiting: results.filter((r) => !r.confirmed).length };
    return;
  }
  await api.delete(`/pilot-results/${enc(resultId)}`);
}

/** Downloads a PDF / XLSX through the shared client (auth headers) and saves it with the server's filename. */
export async function download(path: string, fallback: string): Promise<string> {
  // Brief 144: offline, say why no file comes instead of a button that silently does nothing (same as cad, loi, compliance).
  if (!API_CONFIGURED) throw new ApiError("OFFLINE", `Sample data: ${fallback} is built by the API from your files. Connect the app to download it.`, 0, null);
  let blob: Blob | null = null;
  let name = fallback;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      const m = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "");
      if (m) name = m[1];
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
    timeoutMs: 120_000,
  });
  await client.get(path);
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

export const healthPath = (lineId: string, format: "pdf" | "xlsx") => `/lines/${enc(lineId)}/health?format=${format}`;
export const pilotPdfPath = (pilotId: string) => `/pilots/${enc(pilotId)}/report.pdf`;

const baseName = (file: File) => file.name.replace(/\.[^.]+$/, "").slice(0, 120) || "Machine";

async function machineFor(lineId: string, machineId: string | null, file: File): Promise<string> {
  if (machineId) return machineId;
  const existing = await listMachines(lineId);
  const name = baseName(file);
  return (existing.find((m) => m.name === name) ?? await createMachine(lineId, { name })).id;
}

/** One file on one card, through the importer that already handles it. Never writes to plant systems. */
export async function uploadCardFile(card: CardKey, ctx: { lineId: string; plantId: string; machineId: string | null },
  file: File, onState?: (s: string) => void): Promise<void> {
  if (!API_CONFIGURED) { await pause(400); return; }
  const cb = { onState: (s: string) => onState?.(s) };
  if (card === "plc" || card === "robot_hmi") {
    await ingestIntoMachine(await machineFor(ctx.lineId, ctx.machineId, file), file, cb);
  } else if (card === "manuals") {
    if (!ctx.machineId) throw new Error("Pick the machine this manual belongs to.");
    await uploadManual(ctx.machineId, file, cb);
  } else if (card === "spares") {
    const rooms = await listStorerooms(ctx.plantId);
    const room = rooms[0] ?? await createStoreroom(ctx.plantId, { name: "Main storeroom" });
    const form = new FormData();
    form.append("file", file);
    await api.put(`/storerooms/${enc(room.id)}/items`, { form });
  } else {
    await importWorkOrders(file, { format: "auto", columnMap: {}, dayFirst: false }, cb);
  }
}
