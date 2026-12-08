/** Pure helpers for the shift report and meeting board (brief 93). Unit-tested; no React, no fetch. */
import type { ActionState, Category, MeetingAction, ReportStatus, Tile, TileStatus } from "./types";

export const CATEGORY_LABELS: Record<Category, string> = {
  safety: "Safety", quality: "Quality", delivery: "Delivery", cost: "Cost", other: "Other",
};

export const STATE_LABELS: Record<ActionState, string> = {
  open: "Open", overdue: "Overdue", done: "Done", cancelled: "Cancelled",
};

export type Tone = "danger" | "success" | "neutral";

/** Red / green / no data, each with words (color is never the only signal). */
export function tileTone(status: TileStatus): { tone: Tone; text: string } {
  if (status === "red") return { tone: "danger", text: "Off target" };
  if (status === "green") return { tone: "success", text: "On target" };
  return { tone: "neutral", text: "No data" };
}

export function trendLetter(status: TileStatus): string {
  return status === "red" ? "✕" : status === "green" ? "✓" : "–";
}

export function statusCounts(tiles: Pick<Tile, "status">[]): Record<TileStatus, number> {
  const out: Record<TileStatus, number> = { red: 0, green: 0, no_data: 0 };
  for (const t of tiles) out[t.status] += 1;
  return out;
}

const STATE_RANK: Record<ActionState, number> = { overdue: 0, open: 1, done: 2, cancelled: 3 };

/** Overdue first, then soonest due, undated after dated, closed last. Stable on ties. */
export function sortActions(items: MeetingAction[]): MeetingAction[] {
  return items
    .map((a, i) => ({ a, i }))
    .sort((x, y) => {
      const r = STATE_RANK[x.a.state] - STATE_RANK[y.a.state];
      if (r) return r;
      const dx = x.a.due_on ?? "9999-12-31";
      const dy = y.a.due_on ?? "9999-12-31";
      return dx < dy ? -1 : dx > dy ? 1 : x.i - y.i;
    })
    .map((x) => x.a);
}

function dayNumber(iso: string): number {
  return Math.round(Date.parse(`${iso}T00:00:00Z`) / 86_400_000);
}

export function dueText(due: string | null, today: string): string {
  if (!due) return "No due date";
  const d = dayNumber(due) - dayNumber(today);
  if (d < 0) return `${-d} day${d === -1 ? "" : "s"} overdue`;
  if (d === 0) return "Due today";
  if (d === 1) return "Due tomorrow";
  return `Due ${due}`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const hm = (d: Date) => `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
const md = (d: Date) => `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}`;

/** "Dec 8, 06:00–14:00 UTC", or both days when the shift crosses midnight. Shown in UTC: the API's clock. */
export function windowText(start: string, end: string): string {
  const a = new Date(start);
  const b = new Date(end);
  if (md(a) === md(b)) {
    return `${md(a)}, ${hm(a)}–${hm(b)} UTC`;
  }
  return `${md(a)}, ${hm(a)} – ${md(b)}, ${hm(b)} UTC`;
}

export function reportStatusText(s: ReportStatus): string {
  return s === "draft" ? "Draft: not signed" : s === "signed" ? "Signed: waiting for the incoming lead" : "Acknowledged";
}

const enc = encodeURIComponent;

export function shiftHref(lineId: string, reportId?: string): string {
  return `/lines/${enc(lineId)}/shift${reportId ? `?report=${enc(reportId)}` : ""}`;
}

export function meetingHref(lineId: string, view?: "tv"): string {
  return `/lines/${enc(lineId)}/meeting${view ? `?view=${view}` : ""}`;
}

export function citeText(labels: string[]): string {
  return labels.join(", ");
}

export function isBigScreen(view: string | null | undefined): boolean {
  return view === "tv";
}
