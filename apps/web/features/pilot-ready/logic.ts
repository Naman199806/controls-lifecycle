/** Pilot ready (brief 243): wording and links only. The pass or fail of every checklist line is decided on the server by
 *  the fixed rules in rules/pilot_ready.py; nothing here re-decides it. */
import type { DashboardLine, ImportTemplate, LineStatus, Proof, ReadyItem } from "./types";

export const STATUS_LABEL: Record<LineStatus, string> = { ready: "Pilot ready", in_progress: "In progress", no_data: "No data yet" };
export const STATUS_TONE: Record<LineStatus, "success" | "accent" | "neutral"> = { ready: "success", in_progress: "accent", no_data: "neutral" };

/** The place in the app that fixes a failing line. */
export function fixHref(item: ReadyItem, lineId: string): string {
  const id = encodeURIComponent(lineId);
  switch (item.fix_to) {
    case "import": return `/lines/${id}/data`;
    case "stop-reasons": return `/stop-reasons`;
    case "org": return `/org`;
    case "data-quality": return `/lines/${id}/data-quality`;
    case "shifts": return `/lines/${id}/shifts`;
    default: return `/go-live/pilot-ready`;
  }
}

export function daysLabel(days: number | null): string {
  if (days == null) return "No data yet";
  if (days === 0) return "Data since today";
  return `${days} day${days === 1 ? "" : "s"} of data`;
}

export function summaryLine(lines: DashboardLine[]): string {
  if (!lines.length) return "No lines yet.";
  const ready = lines.filter((l) => l.status === "ready").length;
  return `${ready} of ${lines.length} line${lines.length === 1 ? "" : "s"} pilot ready.`;
}

/** Group the templates the way the picker shows them. */
export function groupTemplates(ts: ImportTemplate[]): { cmms: ImportTemplate[]; mes: ImportTemplate[] } {
  return { cmms: ts.filter((t) => t.group === "cmms"), mes: ts.filter((t) => t.group === "mes") };
}

/** A template's headers present in the chosen file's first line; a file that misses some will ask the person, not guess. */
export function missingHeaders(t: ImportTemplate, fileHeaders: string[]): string[] {
  const have = new Set(fileHeaders.map((h) => h.trim().toLowerCase()));
  return t.headers.filter((h) => !have.has(h.trim().toLowerCase()));
}

/** The proof as plain text for the plant's IT: same words as the API's text endpoint. */
export function proofText(p: Proof): string {
  const out = ["Racklore connections: what we read from your plant", "", p.statement, ""];
  if (!p.connections.length) out.push("No connection is set up yet.");
  for (const c of p.connections) {
    out.push(`${c.plant} / ${c.line}: ${c.kind} at ${c.endpoint} (${c.status})`, `  Direction: ${c.direction} (read only)`,
      `  Reads ${c.signals_read} value${c.signals_read === 1 ? "" : "s"}:`);
    for (const r of c.reads) out.push(`    ${r.address}  as ${r.role.replace(/_/g, " ")}${r.machine ? ` of ${r.machine}` : ""}`);
    if (c.reads_truncated) out.push(`    and ${c.signals_read - c.reads.length} more`);
    out.push("");
  }
  out.push(`Generated ${p.generated_at.slice(0, 10)}.`);
  return out.join("\n");
}
