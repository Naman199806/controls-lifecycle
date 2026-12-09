/** Line readiness (brief 126): wording and bands. The score itself is computed on the server (rules.readiness). */
import type { Readiness, ReadinessPart } from "./types";

export type Band = "low" | "partial" | "good";

export function band(score: number): Band {
  return score >= 75 ? "good" : score >= 40 ? "partial" : "low";
}

export const BAND_LABEL: Record<Band, string> = {
  low: "Racklore knows little about this line yet",
  partial: "Racklore knows part of this line",
  good: "Racklore knows this line well",
};

/** "3 of 5" for counted parts, "Yes / No" for the single-flag parts. */
export function partCount(p: ReadinessPart): string {
  if (p.key === "kpi") return p.have ? "Connected" : "Not connected";
  if (p.key === "stewards") return p.have === 2 ? "Owner and backup" : p.have === 1 ? "Owner or backup only" : "Nobody named";
  if (p.key === "fault_history") return `${p.have} of ${p.total} months`;
  return `${p.have} of ${p.total}`;
}

export function partPercent(p: ReadinessPart): number {
  return p.total <= 0 ? 0 : Math.round((Math.min(p.have, p.total) / p.total) * 100);
}

export function unlocksLabel(n: number): string {
  return n <= 0 ? "No new answers, raises the score" : n === 1 ? "Unlocks 1 answer" : `Unlocks ${n} answers`;
}

export function canCount(r: Readiness): { can: number; cannot: number } {
  return r.machines.reduce((a, m) => ({ can: a.can + m.can.length, cannot: a.cannot + m.cannot.length }), { can: 0, cannot: 0 });
}
