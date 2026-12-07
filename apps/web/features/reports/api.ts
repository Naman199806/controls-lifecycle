/**
 * Risk report services. With the API: JSON for the print page, and xlsx/pdf downloads through the
 * shared client (same auth, tenant and request-id headers; errors arrive as ApiError).
 * Without the API (mock mode): the report is built offline from the mock plant db.
 */
import { API_CONFIGURED, api, createClient } from "@/lib/api";
import {
  getLine, getMachine, getPlant, listLines, listMachineDevices, listMachines, listStorerooms, machineCoverage,
} from "@/features/plants/api";
import type { Machine } from "@/lib/types";
import { buildMockReport, type MockMachineInput } from "./mock-report";
import { filenameFrom, reportApiPath } from "./report-url";
import type { ReportFormat, ReportScope, RiskReport } from "./types";

export { API_CONFIGURED as REPORTS_USE_API };

const today = () => new Date().toISOString().slice(0, 10);

async function storeroomIds(plantId: string): Promise<string[]> {
  return (await listStorerooms(plantId)).map((s) => s.id);
}

async function mockMachine(machine: Machine, lineName: string): Promise<MockMachineInput> {
  const devices = await listMachineDevices(machine.id);
  return { machine, lineName, devices, matches: devices.length ? await machineCoverage(machine.id) : [] };
}

async function plantIdOf(scope: ReportScope, id: string): Promise<string> {
  if (scope === "plant") return id;
  const m = await getMachine(id);
  return (await getLine(m.line_id)).plant_id;
}

export async function getReport(scope: ReportScope, id: string): Promise<RiskReport> {
  if (API_CONFIGURED) {
    const ids = await storeroomIds(await plantIdOf(scope, id)).catch(() => []);
    return api.get<RiskReport>(reportApiPath(scope, id, "json", { storeroomIds: ids }));
  }
  if (scope === "machine") {
    const machine = await getMachine(id);
    const line = await getLine(machine.line_id);
    const plant = await getPlant(line.plant_id);
    return buildMockReport({
      company: "Demo company", scope, scopeName: machine.name, plantName: plant.name, today: today(),
      machines: [await mockMachine(machine, line.name)],
    });
  }
  const plant = await getPlant(id);
  const machines: MockMachineInput[] = [];
  for (const line of await listLines(plant.id)) {
    for (const m of await listMachines(line.id)) machines.push(await mockMachine(m, line.name));
  }
  return buildMockReport({
    company: "Demo company", scope, scopeName: plant.name, plantName: plant.name, today: today(), machines,
  });
}

/** Downloads the xlsx/pdf through the shared client and saves it with the server's filename. */
export async function downloadReport(scope: ReportScope, id: string, format: ReportFormat,
  opts: { plantId?: string; paper?: "a4" | "letter" } = {}): Promise<string> {
  const ids = await storeroomIds(opts.plantId ?? await plantIdOf(scope, id)).catch(() => []);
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
    timeoutMs: 120_000,
  });
  await client.get(reportApiPath(scope, id, format, { paper: opts.paper, storeroomIds: ids }));
  const name = filenameFrom(disposition, `racklore-risk-report.${format}`);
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
