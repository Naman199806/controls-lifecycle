/** Offline job notes (no API configured): the same shapes the API returns, for the demo filler's incidents in
 *  features/incidents/mock.ts ("inc-demo-open" is open, "inc-demo-old" is resolved). Synthetic data only. The rules
 *  stay on the server; this only lets the screens be seen and clicked without one. Kept for the session. */
import type { JobBrief, JobLanguage, JobSummary, JobSummaryConfirmBody, JobSummaryDraftResult, JobSummaryView } from "./types";

const OLD = "inc-demo-old";
const LINE = "line-a1";
const CLOSED = new Set([OLD]);

interface Db { summaries: Record<string, JobSummary>; closed: Set<string>; seq: number }
let db: Db | null = null;

function state(): Db {
  db ??= { summaries: {}, closed: new Set(CLOSED), seq: 0 };
  return db;
}

export function resetMock(): void { db = null; }

const CAM = "0-902-07-411-0";
const RECORDS = [
  { ref: `incident:${OLD}`, slot: "meaning", kind: "incident", title: "Filler PLC cell: bottles falling at infeed", href: `/incidents/${OLD}` },
  { ref: `incident:${OLD}`, slot: "fixes", kind: "incident", title: "Filler PLC cell: bottles falling at infeed", href: `/incidents/${OLD}` },
  { ref: "work_order:wo-4411", slot: "fixes", kind: "work_order", title: "Infeed cam worn, replaced", href: "/work-orders?wo=wo-4411" },
  { ref: "work_order:wo-4411", slot: "part", kind: "work_order", title: "Infeed cam worn, replaced", href: "/work-orders?wo=wo-4411" },
  { ref: "storeroom_item:si-cam", slot: "part", kind: "storeroom_item", title: `Storeroom ${CAM}`, href: `/spares?q=${CAM}` },
  { ref: "loto_template:lt-filler", slot: "safety", kind: "loto_template", title: "LOTO procedure", href: `/lines/${LINE}/loto?machine=mach-filler` },
] as const;

function day(daysAgo: number, locale: JobLanguage): string {
  return new Date(Date.now() - daysAgo * 86400_000).toLocaleDateString(locale === "es" ? "es-MX" : "en-US", { month: "short", day: "numeric" });
}

function text(language: JobLanguage): Record<string, string> {
  const last = day(9, language);
  const before = day(97, language);
  return language === "es" ? {
    meaning: `F-231 la última vez (${last}): atascos en la entrada cada pocos minutos.`,
    fixes: `Lo que lo arregló antes: replaced the worn infeed cam (2 veces, última ${last}; antes ${before}).`,
    part: `Pieza cambiada la última vez: ${CAM} x1 (leva de entrada). Ubicación C-12-1, 1 en el almacén.`,
    safety: "Filler PLC cell tiene un procedimiento de bloqueo y etiquetado (LOTO) registrado (2 fuentes de energía): bloquee y verifique energía cero antes de trabajar con las manos en la máquina.",
  } : {
    meaning: `F-231 last time (${last}): jams at the infeed every few minutes.`,
    fixes: `What fixed it before: replaced the worn infeed cam (2 times, last ${last}; before that ${before}).`,
    part: `Part swapped last time: ${CAM} x1 (infeed cam). Bin C-12-1, 1 on the shelf.`,
    safety: "Filler PLC cell has a LOTO procedure on file (2 energy sources): lock out and verify zero energy before hands-on work.",
  };
}

const LABELS: Record<JobLanguage, Record<string, string>> = {
  en: { meaning: "What it meant last time", fixes: "Fixes that worked", part: "Part and bin", back_up: "Expected back-up time", safety: "Safety" },
  es: { meaning: "Qué significó la última vez", fixes: "Arreglos que funcionaron", part: "Pieza y ubicación", back_up: "Tiempo esperado para arrancar", safety: "Seguridad" },
};

export function mockBrief(stopId: string, language: JobLanguage): JobBrief {
  const base = {
    stop_kind: "incident" as const, stop_id: stopId, title: "Filler PLC cell faulted: infeed jam", machine_name: "Filler PLC cell",
    fault_code: "F-231", is_open: !state().closed.has(stopId), language, rule: "job_brief.select.v1",
    label: "Job brief · records picked by a fixed rule · AI writes the sentences · every line cites a record", dropped: [],
  };
  if (stopId !== "inc-demo-open") {
    return { ...base, ai_status: "no_records", lines: [], records: [], message: language === "es"
      ? "Todavía no hay registros de esta falla en esta máquina." : "No past record for this fault on this machine yet." };
  }
  const lines = text(language);
  const cites = (slot: string) => RECORDS.filter((r) => r.slot === slot).map((r) => r.ref);
  const slots = ["meaning", "fixes", "part", "safety"] as const;
  return {
    ...base, ai_status: "ok", message: null, records: RECORDS.map((r) => ({ ...r })),
    lines: slots.map((slot) => ({
      slot, slot_label: LABELS[language][slot], text: lines[slot], cites: cites(slot),
      origin: slot === "safety" || slot === "fixes" ? "rules" as const : "ai" as const,
      source_text: slot === "safety" && language === "es" ? text("en").safety : null,
    })),
  };
}

export function markClosed(stopId: string): void { state().closed.add(stopId); }

export function mockSummaryView(stopId: string): JobSummaryView {
  const d = state();
  return { incident_id: stopId, stop_closed: d.closed.has(stopId), summary: d.summaries[stopId] ?? null };
}

const SENTENCES: Record<JobLanguage, Array<{ text: string; cites: string[] }>> = {
  en: [
    { text: "Jams every few minutes at the infeed stopped the filler with F-231.", cites: ["o2"] },
    { text: "Replacing the worn infeed cam cleared it.", cites: ["o4"] },
    { text: "Resetting the clutch first did not help.", cites: ["o3"] },
  ],
  es: [
    { text: "Atascos cada pocos minutos en la entrada detuvieron la llenadora con F-231.", cites: ["o2"] },
    { text: "Cambiar la leva de entrada desgastada lo resolvió.", cites: ["o4"] },
    { text: "Reiniciar primero el embrague no ayudó.", cites: ["o3"] },
  ],
};

export function mockDraft(stopId: string, language: JobLanguage): JobSummaryDraftResult {
  const d = state();
  d.seq += 1;
  const sentences = SENTENCES[language];
  const s: JobSummary = {
    id: `js-mock-${d.seq}`, incident_id: stopId, status: "draft", origin: "ai",
    label: "Draft · AI suggestion · needs a person to confirm · every sentence cites the fix log", language,
    draft_text: sentences.map((x) => x.text).join(" "), sentences, text: null, edited: false,
    confirmed_by_name: null, confirmed_at: null, filed: false, line_main_href: null, created_at: new Date().toISOString(),
  };
  d.summaries[stopId] = s;
  return { ai_status: "ok", message: null, dropped: [], summary: s };
}

export function mockConfirm(summaryId: string, body: JobSummaryConfirmBody): JobSummary {
  const d = state();
  const s = Object.values(d.summaries).find((x) => x.id === summaryId);
  if (!s || s.status !== "draft") throw new Error("Only a draft is confirmed.");
  const text = body.text ?? s.draft_text;
  const done: JobSummary = {
    ...s, status: "confirmed", text, edited: text !== s.draft_text, confirmed_by_name: body.your_name,
    confirmed_at: new Date().toISOString(), filed: true, label: `Confirmed by ${body.your_name}${text !== s.draft_text ? " (edited)" : ""}`,
    line_main_href: `/lines/${LINE}/hub/lib-fixes-filler-f231`,
  };
  d.summaries[s.incident_id] = done;
  return done;
}
