/** Voice mode rules that run in the browser (brief 96). Pure: unit-tested.
 *  The server decides the intent and builds the confirm card; the browser only sends the card's calls, in
 *  order, after the person confirms, and understands "confirm" / "cancel" said out loud. */
import { VOICE_LANGS } from "./i18n";
import type { ApiCall, ConfirmCard, VoiceLang } from "./types";

const fold = (s: string) =>
  s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[“”"'.!?¡¿。！？,，]/g, " ")
    .replace(/\s+/g, " ").trim();

/** Spoken confirm / cancel words, any voice language (people mix them). Folded. */
const CONFIRM_WORDS = ["confirm", "confirmed", "yes confirm", "save", "save it", "confirmar", "confirmo", "si confirmar",
  "guardar", "salvar", "confirma", "कन्फर्म", "हाँ", "सेव", "xac nhan", "dong y", "luu", "确认", "保存", "是的"];
const CANCEL_WORDS = ["cancel", "no", "stop", "cancelar", "cancela", "nao", "कैंसल", "रद्द", "नहीं", "huy", "khong",
  "取消", "不要", "不"];

/** "confirm" (or its translation) said on its own, possibly twice or with "yes". */
export function spokenDecision(text: string): "confirm" | "cancel" | null {
  const f = fold(text);
  if (!f || f.split(" ").length > 3) return null;
  if (CONFIRM_WORDS.some((w) => f === w || f === `${w} ${w}` || f === `yes ${w}` || f === `si ${w}`)) return "confirm";
  if (CANCEL_WORDS.some((w) => f === w || f === `${w} ${w}`)) return "cancel";
  return null;
}

/** The browser's language as a voice language; English when not one of the six. */
export function pickLanguage(navigatorLanguages: readonly string[] | undefined): VoiceLang {
  for (const tag of navigatorLanguages ?? []) {
    const code = tag.toLowerCase().split(/[-_]/)[0];
    const hit = VOICE_LANGS.find((l) => l.code === code);
    if (hit) return hit.code;
  }
  return "en";
}

export function localeOf(lang: VoiceLang): string {
  return VOICE_LANGS.find((l) => l.code === lang)?.locale ?? "en-US";
}

export type Poster = (path: string, body: Record<string, unknown>) => Promise<{ id?: string } & Record<string, unknown>>;

/** Send a confirm card's calls in order to the existing endpoints. A call whose path holds "{incident_id}" uses the
 *  card's open incident, or the incident the card's first call just opened. Stops at the first failure. */
export async function runCalls(card: ConfirmCard, post: Poster): Promise<{ incidentId: string | null; results: unknown[] }> {
  let incidentId = card.incident_id;
  const results: unknown[] = [];
  for (const call of card.calls) {
    if (call.method !== "POST") throw new Error(`Unexpected method ${call.method}`);
    const path = resolvePath(call, incidentId);
    const out = await post(path, call.body);
    results.push(out);
    if (call.path === "/incidents" && typeof out.id === "string") incidentId = out.id;
  }
  return { incidentId, results };
}

export function resolvePath(call: ApiCall, incidentId: string | null): string {
  if (!call.path.includes("{incident_id}")) return call.path;
  if (!incidentId) throw new Error("No incident to add this to");
  return call.path.split("{incident_id}").join(encodeURIComponent(incidentId));
}

/** Only these existing endpoints may be called from a voice confirm card. */
export function allowedCall(path: string): "open" | "event" | null {
  if (path === "/incidents") return "open";
  if (/^\/incidents\/[^/]+\/events$/.test(path)) return "event";
  return null;
}
