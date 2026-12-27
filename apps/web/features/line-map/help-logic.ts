/** Fix it from the map (brief 344), no React: the "on it" marks, the causes offered, what waits for a signal and how it
 *  is sent. Read-only toward plant systems: everything here goes to Racklore's own API. */
import { ApiError } from "../../lib/api/client";
import type { Mark, Marks } from "../map-overlays/types";
import { ConflictError, makeItem, type OfflineItem } from "../offline/queue";

export interface Claim { machine_id: string; user_name: string; taken_at: string; mine: boolean }
export interface FixBody { stop_id: string | null; cause: string; fix_text: string; parts: string[]; lasting?: "lasting" | "temporary" | null }
export type HelpOp =
  | { op: "take"; machineId: string; yourName: string }
  | { op: "release"; machineId: string }
  | { op: "fix"; machineId: string; yourName: string; fix: FixBody }
  | { op: "ask"; machineId: string; yourName: string };

export interface HelpSender {
  take(machineId: string, body: { your_name: string; at: string }): Promise<{ on_it?: unknown; ran_again?: boolean }>;
  release(machineId: string, body: { at: string }): Promise<unknown>;
  fix(machineId: string, body: FixBody & { client_id: string; your_name: string }): Promise<unknown>;
  ask(machineId: string, body: { client_id: string; your_name: string }): Promise<unknown>;
}

/** The close-with-the-cause form as typed, kept on the device until it is saved. */
export interface Draft { open: boolean; stopId: string | null; cause: string; fix: string; parts: string; reasonId: string | null; lasting?: "lasting" | "temporary" | null }
export const EMPTY_DRAFT: Draft = { open: false, stopId: null, cause: "", fix: "", parts: "", reasonId: null };

export const helpTarget = (machineId: string) => `machine:${machineId}`;

export function helpItem(op: HelpOp, label: string, at?: string): OfflineItem<HelpOp> {
  return makeItem({ kind: "machine_help", target: helpTarget(op.machineId), label, payload: op, at });
}

/** Send one waiting entry. The item's own id is the retry key, so it is stored once however often it is sent. */
export async function sendHelp(item: OfflineItem, send: HelpSender, words: { ranAgain: string }): Promise<void> {
  const p = item.payload as HelpOp;
  try {
    if (p.op === "take") {
      if ((await send.take(p.machineId, { your_name: p.yourName, at: item.at })).ran_again) throw new ConflictError(words.ranAgain);
    } else if (p.op === "release") await send.release(p.machineId, { at: item.at });
    else if (p.op === "fix") await send.fix(p.machineId, { ...p.fix, client_id: item.id, your_name: p.yourName });
    else await send.ask(p.machineId, { client_id: item.id, your_name: p.yourName });
  } catch (e) {
    // The server's own sentence ("Ana is already on it.") is what the person needs to read.
    if (e instanceof ApiError && e.status === 409) throw new ConflictError(e.message);
    throw e;
  }
}

/** What the server said, changed by what still waits on this device. */
export function onItClaims(server: ReadonlyArray<Claim>, queue: ReadonlyArray<OfflineItem>): Claim[] {
  const by = new Map(server.map((c) => [c.machine_id, c]));
  for (const item of queue) {
    if (item.kind !== "machine_help" || item.status !== "waiting") continue;
    const p = item.payload as HelpOp;
    if (p.op === "release" || p.op === "fix") {
      if (by.get(p.machineId)?.mine) by.delete(p.machineId);
    } else if (p.op === "take" && !by.has(p.machineId)) {
      by.set(p.machineId, { machine_id: p.machineId, user_name: p.yourName, taken_at: item.at, mine: true });
    }
  }
  return [...by.values()];
}

/** "On it" as a worded mark on the machine, first among its marks, on the 2D, 3D and floor TV alike. */
export function onItMarks(marks: Marks | undefined, claims: ReadonlyArray<Claim>, words: (c: Claim) => string): Marks {
  if (!claims.length) return marks ?? NONE;
  const out = new Map<string, ReadonlyArray<Mark>>(marks ?? []);
  for (const c of claims) out.set(c.machine_id, [{ overlay: "onit", level: 2, text: words(c) }, ...(out.get(c.machine_id) ?? [])]);
  return out;
}
const NONE: Marks = new Map();

export interface Chip { text: string; reasonId: string | null }
interface Reason { id: string; label: string }

/** Causes to tap: what was done the earlier times, then the reason the signals suggest and the plant's usual ones. */
export function causeChips(history: ReadonlyArray<{ what: string }>, reasons?: { suggested?: Reason | null; tiles?: ReadonlyArray<Reason> }, max = 6): Chip[] {
  const out = new Map<string, Chip>();
  for (const h of history) out.set(h.what.toLowerCase(), { text: h.what, reasonId: null });
  for (const r of [...(reasons?.suggested ? [reasons.suggested] : []), ...(reasons?.tiles ?? [])]) {
    const key = r.label.toLowerCase();
    out.set(key, { text: out.get(key)?.text ?? r.label, reasonId: out.get(key)?.reasonId ?? r.id });
  }
  return [...out.values()].slice(0, max);
}

/** A card with words half typed, or somebody on it, stays when the machine starts again. */
export const showCard = (o: { stopped: boolean; claim: boolean; draft: Draft }): boolean => o.stopped || o.claim || o.draft.open;
