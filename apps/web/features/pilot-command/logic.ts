/** Labels for the pilot command center (brief 306). Every rule runs in the API
 *  (services/api/src/api/routes/pilot_command.py); this file only words and orders what it returned. */
import type { CheckState, CommandItem, CommandKpi, Decision, Rag } from "./types";

type Tone = "neutral" | "accent" | "success" | "danger" | "info";

export const RAG_LABEL: Record<Rag, string> = { red: "Needs attention", amber: "Watch", green: "No risks" };
export const RAG_TONE: Record<Rag, Tone> = { red: "danger", amber: "accent", green: "success" };
export const DECISION_LABEL: Record<Decision, string> = { go: "Go", no_go: "No-go", not_yet: "Not yet" };
export const DECISION_TONE: Record<Decision, Tone> = { go: "success", no_go: "danger", not_yet: "neutral" };
export const CHECK_LABEL: Record<CheckState, string> = { go: "Met", no_go: "Not met", unknown: "Not known" };
export const CHECK_TONE: Record<CheckState, Tone> = { go: "success", no_go: "danger", unknown: "neutral" };
export const DIRECTION_LABEL: Record<CommandKpi["direction"], string> = {
  better: "Better", worse: "Worse", flat: "About the same", unknown: "Not compared",
};
export const DIRECTION_TONE: Record<CommandKpi["direction"], Tone> = {
  better: "success", worse: "danger", flat: "neutral", unknown: "neutral",
};

const ORDER: Rag[] = ["red", "amber", "green"];

/** Running pilots before finished ones, worst first, then by plant and line. */
export function sortItems(items: CommandItem[]): CommandItem[] {
  return [...items].sort((a, b) => Number(a.ended) - Number(b.ended)
    || ORDER.indexOf(a.status) - ORDER.indexOf(b.status)
    || a.plant.localeCompare(b.plant) || a.line.localeCompare(b.line));
}

export function fmt(v: number | null | undefined): string {
  return v === null || v === undefined ? "–" : v.toLocaleString("en-US", { maximumFractionDigits: 1 });
}

export function day(iso: string | null | undefined): string {
  if (!iso) return "never";
  return new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso)
    .toLocaleDateString("en-GB", { day: "2-digit", month: "short", timeZone: "UTC" });
}

export function when(iso: string | null | undefined): string {
  if (!iso) return "never";
  const t = new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
  return `${day(iso)}, ${t} UTC`;
}

export function change(k: CommandKpi): string {
  if (k.change_pct === null || k.change_pct === undefined) return "–";
  return `${k.change_pct > 0 ? "+" : ""}${fmt(k.change_pct)}%`;
}

/** The text copied for the sponsor: our edited subject and body, nothing added. */
export function noteText(subject: string, body: string): string {
  return `Subject: ${subject}\n\n${body}`;
}
