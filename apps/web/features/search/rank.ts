/**
 * Search everywhere (brief 103): ranking and the static page list. Pure: unit-tested. The data (machines,
 * lines, fault codes...) is loaded by ./load.ts from the existing list APIs; this file only scores.
 *
 * Scoring per query word, best field wins: label prefix 80, word prefix in label 60, compact match
 * (punctuation and case ignored, for catalog numbers and fault codes) 55, label substring 40, keyword 30,
 * sublabel 20 / 10. Every word must match somewhere. Whole-query bonuses: exact label +200, label starts
 * with the query +50. Ties: kind priority, then shorter label, then alphabetical.
 *
 * Brief 263: a word that matches nothing directly is tried as a synonym or abbreviation ("VFD" for "drive", 80% of
 * the score) and then as a typo (one slip in a word of 4 to 7 letters, two from 8: label 35, keyword 22, sublabel
 * 12), so a misspelling ranks below every real match. See ./fuzzy.ts.
 */
import { ADD_DATA_CARDS, cardHref } from "../../components/shell/add-data-cards";
import { moduleHref, NAV_ITEMS, pageHiddenForRole } from "../../components/shell/nav-items";
import { lineDestinations, type RoleView } from "../lines/tabs";
import { defaultCanOpen, type CanOpen } from "../sidebar-prefs/logic";
import { PAGES } from "../sidebar-prefs/pages";
import { machineDestinations } from "../machines/tabs";
import { compactOf, foldPhrases, isNear, synonymsOf } from "./fuzzy";

export type SearchKind = "action" | "page" | "machine" | "line" | "plant" | "fault" | "alarm" | "catalog" | "workorder" | "incident" | "hmi" | "help"
  | "sop" | "ticket" | "person" | "book" | "answer";

export interface SearchItem {
  kind: SearchKind;
  label: string;
  href: string;
  sublabel?: string;
  keywords?: string[];
  /** A key that does the same thing without the palette (shown beside the row). */
  shortcut?: string;
  /** A saved search (recent or pinned): Enter puts these words back in the box instead of opening a page. */
  search?: string;
}

export const KIND_ORDER: SearchKind[] = ["answer", "action", "page", "machine", "line", "plant", "hmi", "fault", "alarm", "catalog", "sop", "workorder", "ticket", "incident", "person", "book", "help"];
export const KIND_LABEL: Record<SearchKind, string> = {
  action: "Actions", page: "Pages", machine: "Machines", line: "Lines", plant: "Plants", fault: "Fault codes", alarm: "Alarm texts", catalog: "Parts and catalog numbers",
  workorder: "Work orders", incident: "Stops", hmi: "HMI screens", help: "Help",
  sop: "SOPs", ticket: "Tickets", person: "People", book: "Line book", answer: "Answer",
};

const lower = (s: string) => s.toLowerCase();
const compact = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
const words = (s: string) => lower(s).split(/[^a-z0-9]+/).filter(Boolean);

function directScore(w: string, item: SearchItem): number {
  const label = lower(item.label);
  const cw = compact(w);
  let best = 0;
  if (label.startsWith(w)) best = 80;
  else if (words(item.label).some((x) => x.startsWith(cw) && cw)) best = 60;
  else if (cw && compact(item.label).includes(cw)) best = 55;
  else if (label.includes(w)) best = 40;
  if (best) return best;
  if (cw && (item.keywords ?? []).some((k) => compact(k).startsWith(cw) || words(k).some((x) => x.startsWith(cw)))) return 30;
  const sub = item.sublabel ?? "";
  if (cw && words(sub).some((x) => x.startsWith(cw))) return 20;
  if (cw && compact(sub).includes(cw)) return 10;
  return 0;
}

/** Typo tolerance: the word is a slip of a word in the label (35), a keyword (22) or the sublabel (12). */
function fuzzyScore(w: string, item: SearchItem): number {
  const cw = compactOf(w);
  if (cw.length < 4) return 0;
  if (words(item.label).some((x) => isNear(cw, x))) return 35;
  // Catalog numbers and fault codes are one token once punctuation is gone ("1756-L83E" for "1756 L83E").
  if (cw.length >= 5 && (item.kind === "catalog" || item.kind === "fault") && isNear(cw, item.label)) return 35;
  if ((item.keywords ?? []).some((k) => words(k).some((x) => isNear(cw, x)))) return 22;
  if (words(item.sublabel ?? "").some((x) => isNear(cw, x))) return 12;
  return 0;
}

function wordScore(w: string, item: SearchItem): number {
  const direct = directScore(w, item);
  if (direct) return direct;
  let syn = 0;
  for (const alt of synonymsOf(w)) syn = Math.max(syn, directScore(alt, item));
  if (syn) return Math.max(1, Math.round(syn * 0.8));
  return fuzzyScore(w, item);
}

export function scoreItem(item: SearchItem, query: string): number {
  const q = lower(query.trim());
  if (!q) return 0;
  let total = 0;
  for (const w of foldPhrases(q).split(/\s+/).filter(Boolean)) {
    const s = wordScore(w, item);
    if (!s) return 0;
    total += s;
  }
  const label = lower(item.label);
  if (label === q || compact(item.label) === compact(q)) total += 200;
  else if (label.startsWith(q)) total += 50;
  return total;
}

export interface RankOptions { limit?: number; perKind?: number }

export function rankSearch(items: SearchItem[], query: string, { limit = 30, perKind = 6 }: RankOptions = {}): SearchItem[] {
  if (!query.trim()) return [];
  const scored = items
    .map((item) => ({ item, score: scoreItem(item, query) }))
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score
      || KIND_ORDER.indexOf(a.item.kind) - KIND_ORDER.indexOf(b.item.kind)
      || a.item.label.length - b.item.label.length
      || a.item.label.localeCompare(b.item.label));
  const seen = new Map<SearchKind, number>();
  const out: SearchItem[] = [];
  for (const { item } of scored) {
    const n = seen.get(item.kind) ?? 0;
    if (n >= perKind) continue;
    seen.set(item.kind, n + 1);
    out.push(item);
    if (out.length >= limit) break;
  }
  return out;
}

const EXTRA_KEYWORDS: Record<string, string[]> = {
  "Shift report": ["handover", "shift"], "Daily meeting": ["standup", "tier meeting", "huddle"],
  "KPIs and losses": ["oee", "downtime", "pareto", "kpi"], "Ideas to improve": ["proposals", "improvements", "kaizen", "payback"],
  "All work": ["work orders", "stops", "pm", "to do"], Equipment: ["machines", "assets", "tree"],
  "PM plan": ["pm", "preventive", "fmea", "maintenance plan"], "PMs due": ["pm", "preventive", "maintenance"],
  "Safety and quality": ["loto", "lockout", "audit"], "Lockout (LOTO)": ["lockout", "tagout"], "OEE and downtime": ["oee", "mtbf", "mttr", "kpi"],
  "PLC program": ["devices", "hardware", "io", "risk"], Stops: ["incidents", "breakdowns"],
  "Line story": ["narrative", "weekly", "why"], "My work": ["today", "tasks", "technician"], Reports: ["scorecard", "export"],
  SOPs: ["sop", "procedure", "standard work"], Library: ["fmea", "doe", "drawings", "designs", "engineering"],
  History: ["timeline", "what happened", "log"], "Downtime log": ["stops", "downtime"], Notes: ["knowledge", "tips", "known issues"],
  Roadmap: ["obsolescence", "capex", "migration"], "Ask the line": ["assistant", "question"],
  "Ask / fault code": ["troubleshoot", "fault", "alarm"], "PLC logic": ["fault trace", "rungs", "ladder"],
  "Find a part": ["select", "installed base", "catalog"], "Fixtures and brackets": ["cad", "3d print"],
};

/**
 * Every page and section by name. Line pages point at the current (or last) line; without one they open the
 * line picker. Machine pages appear only when a machine is in context.
 */
export function pageEntries(ctx: { lineId?: string | null; machineId?: string | null; machineLineId?: string | null }, view: RoleView = {}, can: CanOpen = defaultCanOpen(view.admin ?? null)): SearchItem[] {
  const out: SearchItem[] = [];
  // Brief 183: pages outside the person's role are not listed (they still open by URL); records are unaffected.
  const add = (it: SearchItem) => {
    if (pageHiddenForRole(it.href, view.role, view.admin)) return;
    if (!out.some((o) => o.label === it.label && o.href === it.href)) out.push(it);
  };
  // Brief 231: every page the person can open, whatever their role. The role filter below is for line and machine tabs.
  for (const p of PAGES) {
    if (can(p.key)) out.push({ kind: "page", label: p.item.label, href: moduleHref(p.item, ctx.lineId), sublabel: "Menu", keywords: [...(p.item.aliases ?? []), ...(EXTRA_KEYWORDS[p.item.label] ?? [])] });
  }
  for (const n of NAV_ITEMS) add({ kind: "page", label: n.label, href: n.href, sublabel: "Menu", keywords: EXTRA_KEYWORDS[n.label] });
  add({ kind: "page", label: "My work", href: "/my-work", sublabel: "Menu", keywords: EXTRA_KEYWORDS["My work"] });
  add({ kind: "page", label: "Plant scorecard", href: "/", sublabel: "Menu", keywords: ["manager", "kpi", "downtime cost"] });
  add({ kind: "page", label: "Reports", href: "/reports", sublabel: "Menu", keywords: EXTRA_KEYWORDS.Reports });
  add({ kind: "page", label: "Plants", href: "/plants", sublabel: "Lines" });
  add({ kind: "page", label: "All lines", href: "/lines", sublabel: "Lines" });
  add({ kind: "page", label: "Installed base", href: "/installed-base", sublabel: "Find a part", keywords: ["devices", "inventory"] });
  add({ kind: "page", label: "Voice mode", href: ctx.lineId ? `/voice/${encodeURIComponent(ctx.lineId)}` : "/voice", sublabel: "Lines", keywords: ["voice", "speak", "hands free"] });
  for (const c of ADD_DATA_CARDS) add({ kind: "page", label: c.title, href: cardHref(c, ctx.lineId ?? null), sublabel: "Add data", keywords: c.keywords });
  // Brief 143: every line and machine page, the four line tabs, the three machine tabs and their More menus.
  for (const p of lineDestinations(ctx.lineId ?? "_", view)) {
    add({ kind: "page", label: p.label, href: ctx.lineId ? p.href : "/lines", sublabel: `Line › ${p.section}`, keywords: EXTRA_KEYWORDS[p.label] });
  }
  if (ctx.machineId) {
    for (const p of machineDestinations(ctx.machineId, ctx.machineLineId ?? ctx.lineId)) {
      add({ kind: "page", label: p.label, href: p.href, sublabel: `Machine › ${p.section}`, keywords: EXTRA_KEYWORDS[p.label] });
    }
  }
  return out;
}
