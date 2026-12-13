/** Pure helpers for the phone fault view (brief 177): likely causes ranked by past fixes on this machine,
 *  the steps, the spare's bin, and the fix-log draft kept on the phone. Cited facts only: nothing here says a
 *  part is compatible or safe to install. */
import type { FloorCard, FloorFix, FloorLineMain, FloorSpare } from "./types";

export const normCode = (s: string | null | undefined) => (s ?? "").trim().toUpperCase();

export interface Cite { label: string; when: string | null }
export interface Cause {
  fix: string;
  times: number;                 // how often this fix was done on this machine
  matchesCode: boolean;          // done for this exact fault code
  lastDone: string | null;
  cites: Cite[];                 // past incident / work order the fix came from
  steps: string[];
  stepsSource: string | null;    // where the steps are from (line main revision), or null when it is the fix text
  spares: FloorSpare[];          // spares named in the fix text, with bin and quantity
}

const sameFix = (s: string) => s.trim().toLowerCase().replace(/\s+/g, " ");

/** "1. Check the regulator\n2. Reset F-217" -> ["Check the regulator", "Reset F-217"]. */
export function splitSteps(text: string | null | undefined): string[] {
  return (text ?? "").split(/\r?\n|(?<=[.;])\s+(?=\d+[.)]\s)/).map((l) => l.replace(/^\s*(?:\d+[.)]|[-*•])\s*/, "").trim()).filter(Boolean);
}

function lineMainFor(card: FloorCard, code: string): FloorLineMain | null {
  const lm = card.line_main ?? [];
  return lm.find((x) => code && `${x.title} ${x.text ?? ""}`.toUpperCase().includes(code)) ?? null;
}

const cite = (f: FloorFix): Cite => ({ label: `${f.source === "incident" ? "Past incident" : "Work order"} ${f.title}`, when: f.done_at });

/** Causes for a fault code, ranked: fixes done for this code first, then by how often, then most recent. */
export function rankCauses(card: FloorCard, codeIn: string): Cause[] {
  const code = normCode(codeIn);
  const groups = new Map<string, FloorFix[]>();
  for (const f of card.fixes) {
    const k = sameFix(f.fix);
    groups.set(k, [...(groups.get(k) ?? []), f]);
  }
  const lm = lineMainFor(card, code);
  const lmSteps = splitSteps(lm?.text);
  const causes: Cause[] = [...groups.values()].map((fs) => {
    const fix = fs[0].fix;
    const dates = fs.map((f) => f.done_at).filter((d): d is string => !!d).sort();
    const matches = fs.some((f) => normCode(f.fault_code) === code && !!code);
    const steps = matches && lmSteps.length ? lmSteps : splitSteps(fix);
    return {
      fix, times: fs.length, matchesCode: matches, lastDone: dates.at(-1) ?? null,
      cites: fs.map(cite),
      steps: steps.length ? steps : [fix],
      stepsSource: matches && lmSteps.length && lm ? `Line main${lm.revision ? `, revision ${lm.revision}` : ""}: ${lm.title}` : null,
      spares: card.spares.filter((p) => fix.toUpperCase().includes(p.raw_catalog_number.toUpperCase()) || fix.toUpperCase().includes(p.catalog_number.toUpperCase())),
    };
  });
  return causes.sort((a, b) => Number(b.matchesCode) - Number(a.matchesCode) || b.times - a.times || (b.lastDone ?? "").localeCompare(a.lastDone ?? ""));
}

/** Where a spare sits: "Akron main crib B-8", or null when it is not on the shelf. */
export function spareWhere(p: FloorSpare): string | null {
  const w = p.locations[0];
  return w ? `${w.storeroom}${w.bin ? ` ${w.bin}` : ""}` : null;
}

// ---- the fix-log draft, kept on the phone until it is saved ----

export interface FixDraft { note: string; steps: string[]; parts: { catalog_number: string; quantity: number }[]; minutes: number | null }
export const draftKey = (machineId: string, code: string | null) => `cl.floor.draft.v1.${machineId}.${code ?? "-"}`;

export function readDraft(store: Pick<Storage, "getItem">, key: string): FixDraft | null {
  try {
    const d = JSON.parse(store.getItem(key) ?? "null") as Partial<FixDraft> | null;
    if (!d || typeof d !== "object") return null;
    return {
      note: typeof d.note === "string" ? d.note : "",
      steps: Array.isArray(d.steps) ? d.steps.filter((s): s is string => typeof s === "string") : [],
      parts: Array.isArray(d.parts) ? d.parts.filter((p) => p && typeof p.catalog_number === "string" && typeof p.quantity === "number") : [],
      minutes: typeof d.minutes === "number" ? d.minutes : null,
    };
  } catch { return null; }
}

export const isEmptyDraft = (d: FixDraft) => !d.note.trim() && d.steps.length === 0 && d.parts.length === 0 && d.minutes == null;

export function writeDraft(store: Pick<Storage, "setItem" | "removeItem">, key: string, d: FixDraft): void {
  try { if (isEmptyDraft(d)) store.removeItem(key); else store.setItem(key, JSON.stringify(d)); } catch { /* private mode: nothing to keep */ }
}

/** The note sent: the steps picked, then anything typed. */
export const composeNote = (d: Pick<FixDraft, "note" | "steps">) => [...d.steps, d.note.trim()].filter(Boolean).join(". ").replace(/\.\./g, ".");
