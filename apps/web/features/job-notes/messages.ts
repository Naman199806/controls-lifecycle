/** Screen text for the job brief and job summary cards, English and Spanish (brief 131 rules: part numbers, codes
 *  and bins are data and never go through here). Kept in this feature so the shared catalogs stay with brief 131;
 *  messages.test.ts checks both languages have every key. */
import type { Locale } from "@/lib/i18n";

const en = {
  "brief.title": "Job brief",
  "brief.subtitle": "From this machine's past stops · every line cites a record",
  "brief.ai": "AI wrote this line · needs review",
  "brief.rules": "Written from the record",
  "brief.sources": "Sources",
  "brief.empty.title": "No past record for this fault yet",
  "brief.empty.body": "Once a stop like this is fixed and its summary confirmed, the fix shows up here next time.",
  "brief.english": "English source",
  "brief.reload": "Reload",
  "summary.title": "Job summary",
  "summary.subtitle": "Filed to line main once you confirm it",
  "summary.open": "Resolve the stop first. The summary is drafted from its fix log, comments and parts used.",
  "summary.none": "No summary yet. Draft one from the fix log: 2 to 4 sentences for the next person.",
  "summary.draft": "Draft summary",
  "summary.redraft": "Draft again",
  "summary.confirm": "Confirm and file",
  "summary.edit": "Edit",
  "summary.confirmEdit": "Confirm edit and file",
  "summary.cancel": "Cancel",
  "summary.yourName": "Your name",
  "summary.yourNameHint": "Shown as the person who confirmed it",
  "summary.editLabel": "Your version",
  "summary.notFiled": "Not in line main until a person confirms it.",
  "summary.filed": "Filed to line main",
  "summary.filedNoLine": "Confirmed. This stop has no machine on a line, so it was not filed to line main.",
  "summary.openMain": "Open in line main",
  "summary.confirmedBy": "Confirmed by {name}",
  "summary.working": "Working…",
};

export type MessageKey = keyof typeof en;

const es: Record<MessageKey, string> = {
  "brief.title": "Resumen antes del trabajo",
  "brief.subtitle": "De las paradas anteriores de esta máquina · cada línea cita un registro",
  "brief.ai": "Línea escrita por IA · necesita revisión",
  "brief.rules": "Escrita a partir del registro",
  "brief.sources": "Fuentes",
  "brief.empty.title": "Todavía no hay registros de esta falla",
  "brief.empty.body": "Cuando una parada así se arregle y se confirme su resumen, el arreglo aparecerá aquí la próxima vez.",
  "brief.english": "Texto original en inglés",
  "brief.reload": "Recargar",
  "summary.title": "Resumen del trabajo",
  "summary.subtitle": "Se archiva en la línea principal cuando usted lo confirma",
  "summary.open": "Primero resuelva la parada. El resumen se redacta con su registro de arreglos, comentarios y piezas usadas.",
  "summary.none": "Todavía no hay resumen. Redacte uno con el registro: de 2 a 4 oraciones para la próxima persona.",
  "summary.draft": "Redactar resumen",
  "summary.redraft": "Redactar de nuevo",
  "summary.confirm": "Confirmar y archivar",
  "summary.edit": "Editar",
  "summary.confirmEdit": "Confirmar cambios y archivar",
  "summary.cancel": "Cancelar",
  "summary.yourName": "Su nombre",
  "summary.yourNameHint": "Aparece como la persona que lo confirmó",
  "summary.editLabel": "Su versión",
  "summary.notFiled": "No está en la línea principal hasta que una persona lo confirme.",
  "summary.filed": "Archivado en la línea principal",
  "summary.filedNoLine": "Confirmado. Esta parada no tiene una máquina en una línea, así que no se archivó en la línea principal.",
  "summary.openMain": "Abrir en la línea principal",
  "summary.confirmedBy": "Confirmado por {name}",
  "summary.working": "Procesando…",
};

export const MESSAGES: Record<Locale, Record<MessageKey, string>> = { en, es };

export function jt(locale: Locale, key: MessageKey, vars?: Record<string, string>): string {
  const raw = MESSAGES[locale]?.[key] ?? en[key];
  return vars ? raw.replace(/\{(\w+)\}/g, (m, k: string) => vars[k] ?? m) : raw;
}
