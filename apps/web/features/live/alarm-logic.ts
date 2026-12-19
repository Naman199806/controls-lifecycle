import type { AlarmCountRow, RateBand, StopSuggestion } from "./alarm-types";

/** Words and a glyph for each band, so colour is never the only signal. Bands per 10 minutes follow EEMUA 191. */
export const BAND_STYLE: Record<RateBand, { label: string; glyph: string; note: string; tone: "neutral" | "success" | "info" | "danger" }> = {
  acceptable: { label: "Acceptable", glyph: "✓", note: "1 alarm per 10 minutes or fewer", tone: "success" },
  manageable: { label: "Manageable", glyph: "!", note: "up to 2 alarms per 10 minutes", tone: "info" },
  over_capacity: { label: "Over capacity", glyph: "▲", note: "more than 2 alarms per 10 minutes", tone: "danger" },
  no_data: { label: "No alarms", glyph: "–", note: "no alarms in this period", tone: "neutral" },
};

export function formatRate(perHour: number): string {
  if (!Number.isFinite(perHour)) return "—";
  return `${perHour >= 10 ? Math.round(perHour) : Math.round(perHour * 10) / 10}/h`;
}

export function sharePct(share: number): string {
  if (!Number.isFinite(share) || share <= 0) return "0%";
  const p = share * 100;
  return p < 1 ? "<1%" : `${Math.round(p)}%`;
}

export function standingText(hours: number): string {
  if (!Number.isFinite(hours)) return "—";
  return hours >= 48 ? `${Math.round(hours / 24)} days` : `${Math.round(hours)} h`;
}

export function floodText(count: number, minutes: number): string {
  if (count === 0) return "None";
  return `${count} ${count === 1 ? "flood" : "floods"}, ${Math.round(minutes)} min`;
}

/** What to say about a stop's alarm: the alarm text first, the suggested reason second. */
export function suggestionLine(s: StopSuggestion): string {
  return s.suggested_reason
    ? `${s.alarm_text} → suggested reason: ${s.suggested_reason}`
    : `${s.alarm_text} (no reason learned for this alarm yet)`;
}

/** Undecided suggestions first, newest stop first. */
export function orderSuggestions(list: StopSuggestion[]): StopSuggestion[] {
  const rank = (s: StopSuggestion) => (s.state === "pending" ? 0 : 1);
  return [...list].sort((a, b) => rank(a) - rank(b) || b.stop_started_at.localeCompare(a.stop_started_at));
}

export function decide(list: StopSuggestion[], stopId: string, state: "confirmed" | "dismissed"): StopSuggestion[] {
  return list.map((s) => (s.stop_id === stopId && s.state === "pending" ? { ...s, state } : s));
}

export function topSummary(top: AlarmCountRow[]): string | null {
  if (top.length === 0) return null;
  const total = top.reduce((n, r) => n + r.share, 0);
  return `The top ${top.length} alarms make up ${sharePct(total)} of all alarms.`;
}
