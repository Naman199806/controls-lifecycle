/**
 * Answer cards (brief 263): a fault code shows its last 3 written fixes and the line book page; a part number shows
 * stock, where it is used and its alternates. The facts come from the API (fault history, spares, the catalog's
 * successor links); this file only decides which card a query asks for and turns the facts into rows. The rows are
 * ordinary search results, so arrows and Enter work on them like on any other. Nothing here judges: an alternate
 * is shown only with the catalog's own kind and source, and "no alternates on file" is said when there are none.
 * No LLM, no scoring.
 */
import type { PastFix } from "../fault-history/types";
import { compactOf } from "./fuzzy";
import type { SearchItem } from "./rank";

export type AnswerAsk =
  | { kind: "fault"; code: string; meaning: string | null; machineId: string | null; machineIds: string[] }
  | { kind: "part"; catalog: string };

export interface PartCard {
  catalog_number: string;
  series: string | null;
  stock: { plant: string; plant_id: string; on_hand: number; min_qty: number; bin: string | null }[];
  used: { machine_id: string; machine: string; line: string; qty: number; critical: boolean }[];
  alternates: { catalog_number: string; series: string | null; kind: string; source_url: string }[];
}

export const ALTERNATE_KIND: Record<string, string> = {
  drop_in: "drop-in per the source",
  needs_program_change: "needs a program change",
  needs_rewire: "needs rewiring",
  needs_migration: "needs a migration",
};

export const MAX_MACHINES = 5;
const enc = encodeURIComponent;
const machineOf = (href: string) => /^\/machines\/([^/?#]+)/.exec(href)?.[1] ?? null;

/** What the person is asking for, when it is exactly one fault code or one part number the index knows. */
export function detectAnswer(query: string, items: SearchItem[]): AnswerAsk | null {
  const cq = compactOf(query);
  if (cq.length < 3) return null;
  const faults = items.filter((i) => i.kind === "fault" && compactOf(i.label) === cq);
  if (faults.length) {
    // The same code is often on several machines; the card reads the fixes of each (a few), the book page is the first one's.
    const machineIds = [...new Set(faults.map((f) => machineOf(f.href)).filter((m): m is string => !!m))].slice(0, MAX_MACHINES);
    return { kind: "fault", code: faults[0].label, meaning: faults[0].keywords?.[0] ?? null, machineId: machineIds[0] ?? null, machineIds };
  }
  // A part number carries a digit; "cap" or "press" is a word, not a part.
  const part = /\d/.test(cq) ? items.find((i) => i.kind === "catalog" && compactOf(i.label) === cq) : undefined;
  return part ? { kind: "part", catalog: part.label } : null;
}

const host = (url: string) => { try { return new URL(url).host; } catch { return "source"; } };
const day = (iso: string) => iso.slice(0, 10);

export function faultAnswer(ask: Extract<AnswerAsk, { kind: "fault" }>, fixes: PastFix[]): { title: string; rows: SearchItem[] } {
  const rows: SearchItem[] = fixes.slice(0, 3).map((f): SearchItem => ({
    kind: "answer", label: `${day(f.fixed_at)} · ${f.fixed_by}: ${f.fix_text || f.cause}`,
    sublabel: [`Ticket #${f.ticket_number}`, f.cause && f.fix_text ? `cause: ${f.cause}` : "", f.parts.length ? f.parts.join(", ") : ""].filter(Boolean).join(" · "),
    href: f.href,
  }));
  if (!rows.length) {
    rows.push({ kind: "answer", label: `No fix written down yet for ${ask.code}`, sublabel: "Close a ticket with what fixed it and it shows here",
      href: ask.machineId ? `/machines/${enc(ask.machineId)}/troubleshoot?code=${enc(ask.code)}` : "/troubleshoot" });
  }
  if (ask.machineId) rows.push({ kind: "answer", label: "Line book page", sublabel: "Settings, safety notes and contacts for this machine", href: `/machines/${enc(ask.machineId)}/book` });
  return { title: `${ask.code}${ask.meaning ? ` · ${ask.meaning}` : ""}: last ${rows.length > 1 || fixes.length ? "fixes" : "fix"}`, rows };
}

export function partAnswer(card: PartCard): { title: string; rows: SearchItem[] } {
  const cat = card.catalog_number + (card.series ? `/${card.series}` : "");
  const spares = `/spares?catalog=${enc(cat)}`;
  const rows: SearchItem[] = [];
  if (card.stock.length) {
    for (const s of card.stock) {
      rows.push({ kind: "answer", label: `${s.on_hand} in stock at ${s.plant}${s.on_hand <= s.min_qty ? " (at or below minimum)" : ""}`,
        sublabel: s.bin ? `Bin ${s.bin}` : undefined, href: spares });
    }
  } else rows.push({ kind: "answer", label: "Not in any storeroom", sublabel: "No stock count on file", href: spares });
  for (const u of card.used.slice(0, 5)) {
    rows.push({ kind: "answer", label: `Used on ${u.machine}`, sublabel: [u.line, `${u.qty} installed`, u.critical ? "critical" : ""].filter(Boolean).join(" · "),
      href: `/machines/${enc(u.machine_id)}/parts` });
  }
  if (!card.used.length) rows.push({ kind: "answer", label: "Not on any machine's parts list", href: spares });
  if (card.alternates.length) {
    for (const a of card.alternates) {
      rows.push({ kind: "answer", label: `Alternate: ${a.catalog_number}${a.series ? `/${a.series}` : ""}`,
        sublabel: `${ALTERNATE_KIND[a.kind] ?? a.kind} · source ${host(a.source_url)}`, href: `/spares?catalog=${enc(a.catalog_number)}` });
    }
  } else rows.push({ kind: "answer", label: "No alternates on file", sublabel: "Only sourced catalog links are shown, never a guess", href: spares });
  return { title: `${cat}: stock, where used, alternates`, rows };
}
