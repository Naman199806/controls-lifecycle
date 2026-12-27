/** Names we know (brief 329). Offline there is nothing to ask about, so every call answers empty. */
import { api, API_CONFIGURED } from "@/lib/api";

export type NameKind = "line" | "machine";
export interface NameOption { id: string; name: string; line_id: string; line_name: string; plant_id: string }
export interface CheckedName { name: string; status: "exact" | "known" | "ask" | "none" | "other"; target: NameOption | null; closest?: NameOption[] }
export interface CheckedNames { items: CheckedName[]; options: NameOption[] }

export async function checkNames(kind: NameKind, names: string[], scope: { lineId?: string; plantId?: string } = {}): Promise<CheckedNames> {
  if (!API_CONFIGURED || names.length === 0) return { items: [], options: [] };
  return api.post<CheckedNames>("/known-names/check", {
    body: { kind, names: names.slice(0, 200), line_id: scope.lineId || null, plant_id: scope.plantId || null },
  });
}

/** `targetId` null with `same` false: a machine name that is none of ours. */
export async function answerName(kind: NameKind, name: string, targetId: string | null, same: boolean): Promise<void> {
  if (!API_CONFIGURED) return;
  await api.post("/known-names", { body: { kind, name, target_id: targetId, same } });
}
