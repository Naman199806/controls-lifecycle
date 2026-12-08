/**
 * Saved machine risk (GET /machines/{id}/risk, POST /machines/{id}/risk/refresh). Read-only toward plant
 * systems: a refresh only recomputes and stores the rule-based score in Racklore's own database.
 * Offline, the whole-machine score comes from the sample stand-in in ./machine-risk.
 */
import { api, API_CONFIGURED } from "@/lib/api";
import type { Machine } from "@/lib/types";
import { mockEquipmentRisk, type EquipmentRisk, type SavedMachineRisk } from "./machine-risk";

export interface OwnRisk {
  /** The whole machine's own score; null when it is scored through its devices only or not refreshed yet. */
  equipment: EquipmentRisk | null;
  /** The saved risk record (null offline). Its `scores` carry the device lifecycle used. */
  saved: SavedMachineRisk | null;
  computedAt: string | null;
  sample: boolean;
}

const enc = encodeURIComponent;

function fromSaved(saved: SavedMachineRisk): OwnRisk {
  return { equipment: saved.equipment ?? null, saved, computedAt: saved.computed_at ?? null, sample: false };
}

function mock(machine: Machine): OwnRisk {
  return { equipment: mockEquipmentRisk(machine), saved: null, computedAt: null, sample: true };
}

export async function getOwnRisk(machine: Machine): Promise<OwnRisk> {
  if (!API_CONFIGURED) return mock(machine);
  return fromSaved(await api.get<SavedMachineRisk>(`/machines/${enc(machine.id)}/risk`));
}

export async function refreshOwnRisk(machine: Machine): Promise<OwnRisk> {
  if (!API_CONFIGURED) return mock(machine);
  return fromSaved(await api.post<SavedMachineRisk>(`/machines/${enc(machine.id)}/risk/refresh`, { body: {} }));
}
