/** Retrofit services. Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.
 *  Offline (no API configured) they run on ./mock. */
import { api, API_CONFIGURED, createClient } from "@/lib/api";
import { filenameFrom } from "./logic";
import { MOCK_IO, MOCK_SENSORS, mockNoTags, mockPack, type MockScenario } from "./mock";
import type { PackRequest, RetrofitPack, SensorOptions, SpareIo } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const never = <T,>() => new Promise<T>(() => {});

export async function getSpareIo(machineId: string, machineName: string, scenario: MockScenario = "data"): Promise<SpareIo> {
  if (!API_CONFIGURED) {
    if (scenario === "loading") return never();
    await pause(150);
    if (scenario === "error") throw new Error("Could not read this machine's PLC program (mock error).");
    if (scenario === "empty") return { ...MOCK_IO, cards: [], unknown_modules: [], suggested: null, counts: { cards: 0, free: 0, used: 0, verify: 0 }, machine_id: machineId, machine_name: machineName };
    const io = machineName.toLowerCase().includes("aml") ? mockNoTags(MOCK_IO) : MOCK_IO;
    return { ...io, machine_id: machineId, machine_name: machineName };
  }
  return api.get<SpareIo>(`/machines/${enc(machineId)}/retrofit/io`);
}

export async function getSensorOptions(scenario: MockScenario = "data"): Promise<SensorOptions> {
  if (!API_CONFIGURED) {
    if (scenario === "loading") return never();
    await pause(100);
    return MOCK_SENSORS;
  }
  return api.get<SensorOptions>("/retrofit/sensors");
}

export async function buildPack(machineId: string, machineName: string, req: PackRequest): Promise<RetrofitPack> {
  if (!API_CONFIGURED) { await pause(300); return mockPack(machineId, machineName, req); }
  return api.post<RetrofitPack>(`/machines/${enc(machineId)}/retrofit/pack`, { body: req });
}

/** Saves the printable PDF from the API. Offline there is no PDF renderer: the browser's print dialog is used. */
export async function exportPackPdf(machineId: string, req: PackRequest): Promise<string> {
  if (!API_CONFIGURED) { window.print(); return "print"; }
  let blob: Blob | null = null;
  let disposition: string | null = null;
  // The shared client parses JSON; hand it a stub body on success and keep the real bytes here.
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      disposition = res.headers.get("Content-Disposition");
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
    timeoutMs: 60_000,
  });
  await client.post(`/machines/${enc(machineId)}/retrofit/pack/pdf`, { body: req });
  const name = filenameFrom(disposition, "retrofit-pack.pdf");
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
