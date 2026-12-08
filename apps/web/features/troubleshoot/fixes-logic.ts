/** "Fixes for this fault" (brief 108), pure helpers. Unit-tested in fixes-logic.test.ts. */
import type { BulletinAlert, FixTier, Fixes, RankedFix } from "./fixes-types";

export const TIER_LABEL: Record<FixTier, string> = {
  oem: "OEM fault-code entry",
  plant: "Plant fix",
  manual: "Manual page",
};

export const TIER_TONE: Record<FixTier, "accent" | "success" | "neutral"> = { oem: "accent", plant: "success", manual: "neutral" };

export const ORIGIN_LABEL = { oem: "Published by the OEM", rule: "Fault table, confirmed", ai: "Read by AI, confirmed" } as const;

/** Items grouped by tier in rank order; empty tiers left out. The API already ranks; this never re-sorts. */
export function groupByTier(items: RankedFix[]): { tier: FixTier; items: RankedFix[] }[] {
  const out: { tier: FixTier; items: RankedFix[] }[] = [];
  for (const i of items) {
    const last = out[out.length - 1];
    if (last && last.tier === i.tier) last.items.push(i);
    else out.push({ tier: i.tier, items: [i] });
  }
  return out;
}

/** Open bulletins first, urgent first. */
export function orderedBulletins(b: BulletinAlert[]): BulletinAlert[] {
  const sev = { urgent: 0, advisory: 1, info: 2 } as const;
  return [...b].filter((x) => x.status === "open").sort((a, c) => sev[a.bulletin.severity] - sev[c.bulletin.severity]);
}

/** One line under the heading: "2 OEM entries · 1 plant fix · 3 manual pages" or the empty sentence. */
export function countsLine(f: Fixes): string {
  const n = (k: FixTier, one: string, many: string) => (f.counts[k] ? `${f.counts[k]} ${f.counts[k] === 1 ? one : many}` : null);
  const bits = [n("oem", "OEM entry", "OEM entries"), n("plant", "plant fix", "plant fixes"), n("manual", "manual page", "manual pages")].filter(Boolean);
  return bits.length ? bits.join(" · ") : "Nothing on file for this code yet: no OEM entry, no recorded fix, no manual page names it.";
}

/** Fault codes are matched the API's way: letters and digits, leading zeros dropped. */
export function codeKey(code: string | null | undefined): string {
  return (code ?? "").toUpperCase().replace(/[^A-Z0-9]/g, "").replace(/(?<!\d)0+(?=\d)/g, "");
}
