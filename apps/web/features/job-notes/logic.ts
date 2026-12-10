/** Pure helpers for the job brief and job summary cards. The API decides; these only shape what is shown and sent. */
import type { JobBrief, JobBriefLine, JobBriefRecord, JobSummary, JobSummaryConfirmBody } from "./types";

/** The records a line cites, in the order it cites them. A cite with no record is left out (never shown as a link). */
export function citedRecords(brief: JobBrief, line: JobBriefLine): JobBriefRecord[] {
  const by = new Map(brief.records.map((r) => [r.ref, r]));
  return line.cites.map((c) => by.get(c)).filter((r): r is JobBriefRecord => r != null);
}

const CHIPS: Record<"en" | "es", Record<string, string>> = {
  en: { incident: "Stop", work_order: "Work order", fault_code: "Manual", storeroom_item: "Storeroom",
    loto_template: "LOTO", back_up_time: "History", other: "Record" },
  es: { incident: "Parada", work_order: "Orden de trabajo", fault_code: "Manual", storeroom_item: "Almacén",
    loto_template: "LOTO", back_up_time: "Historial", other: "Registro" },
};

/** Short chip text for a cited record (a confirmed summary in line main says so). */
export function recordChip(r: JobBriefRecord, locale: "en" | "es" = "en"): string {
  if (r.href.includes("/hub/")) return locale === "es" ? "Línea principal" : "Line main";
  return CHIPS[locale][r.kind] ?? CHIPS[locale].other;
}

/** The confirm body: the draft as it is (no text sent) or the person's edit. Null when it cannot be sent yet. */
export function confirmBody(s: JobSummary, name: string, edited: string | null): JobSummaryConfirmBody | null {
  const who = name.trim();
  if (!who || who.length > 120 || s.status !== "draft") return null;
  if (edited == null) return { your_name: who };
  const text = edited.trim();
  if (!text || text.length > 4000) return null;
  return text === s.draft_text.trim() ? { your_name: who } : { your_name: who, text };
}

/** True when the summary may be in line main. Only a confirmed and filed summary is. */
export function inLineMain(s: JobSummary | null): boolean {
  return s != null && s.status === "confirmed" && s.filed;
}
