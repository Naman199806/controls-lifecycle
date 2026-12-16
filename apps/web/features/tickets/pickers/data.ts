"use client";
/**
 * What the ticket pickers read (brief 222): the plant, a machine's recent stops, its parts with stock, and whether this
 * person may make a label. Offline (no API) the stops are a small sample, labelled as such on screen. Nothing here
 * writes to a PLC, MES or CMMS.
 */
import { useMemo } from "react";
import { getPermissions } from "@/features/permissions/api";
import { usePersona } from "@/features/personas/persona-provider";
import { listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { bookApi } from "@/features/spares/book-api";
import { partKey } from "@/features/spares/book-logic";
import type { MachinePart, StockRow } from "@/features/spares/book-types";
import { api, API_CONFIGURED } from "@/lib/api";
import type { PartRef } from "./rank";

const enc = encodeURIComponent;

export function usePlantId(): string | null {
  return useLoad(async () => (await listPlants())[0]?.id ?? null, []).data;
}

export interface Stop { id: string; started_at: string; minutes: number | null; fault_code: string | null; reason: string | null }

const sampleStops = (now: number): Stop[] => [
  [2, 14, "F-401", null], [5, 4, null, "Jam at infeed"], [27, 25, "F21", "Sensor fault"], [51, null, "COMMLOSS", null], [100, 6, "F7", "Label roll empty"],
].map(([h, minutes, fault_code, reason], i) => ({
  id: `sample-stop-${i + 1}`, started_at: new Date(now - (h as number) * 3_600_000).toISOString(), minutes: minutes as number | null,
  fault_code: fault_code as string | null, reason: reason as string | null,
}));

export function useRecentStops(machineId: string | null) {
  return useLoad<Stop[] | null>(async () => {
    if (!machineId) return [];
    if (!API_CONFIGURED) return sampleStops(Date.now());
    const found = await api.get<{ stop_id: string; started_at: string; minutes: number | null; fault_code: string | null; reason: string | null }[]>(`/machines/${enc(machineId)}/stops`, { query: { days: 7 } });
    return found.map(({ stop_id, ...s }) => ({ id: stop_id, ...s }));
  }, [machineId]);
}

function refs(parts: MachinePart[], machineName: string, stock: Map<string, StockRow>): PartRef[] {
  return parts.map((p) => {
    const row = stock.get(partKey(p.base_catalog_number, p.series));
    return {
      catalog_number: p.catalog_number, description: p.description ?? "", vendor: p.vendor, machine_id: p.machine_id, machine_name: machineName,
      critical: p.critical, available: row ? row.available : null, min_qty: row?.min_qty ?? 0, bin: row?.bin ?? null, stock_id: row?.id ?? null,
    };
  });
}

/** This machine's parts list and the rest of the line's, each with the storeroom's stock. Loaded only when `wanted`. */
export function useMachineParts(wanted: boolean, plantId: string | null, machine: { id: string; name: string } | null, others: { id: string; name: string }[]) {
  return useLoad<{ own: PartRef[]; line: PartRef[] } | null>(async () => {
    if (!wanted || !plantId || !machine) return null;
    const [stockRows, own, line] = await Promise.all([
      bookApi.stock(plantId), bookApi.parts(machine.id),
      Promise.all(others.slice(0, 20).map(async (m) => ({ m, parts: await bookApi.parts(m.id) }))),
    ]);
    const stock = new Map(stockRows.map((s) => [partKey(s.base_catalog_number, s.series), s]));
    return { own: refs(own, machine.name, stock), line: line.flatMap(({ m, parts }) => refs(parts, m.name, stock)) };
  }, [wanted, plantId, machine?.id, others.map((m) => m.id).join(",")]);
}

/** Brief 206: may this person make a new label? The server refuses too; this decides whether to offer it. */
export function useCanCreateLabel(): boolean {
  const { profile } = usePersona();
  const { data } = useLoad(async () => (API_CONFIGURED ? (await getPermissions()).me.allowed.includes("tickets.create_label") : null), []);
  return useMemo(() => (API_CONFIGURED ? data === true : profile?.persona !== "quality"), [data, profile?.persona]);
}
