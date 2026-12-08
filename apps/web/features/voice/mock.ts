/** Offline (no API configured) voice mode: replies generated from the real voice route and fixed rules over the
 *  demo line (demo-data.ts). Example phrases get their prepared replies, in their language; bypass and controller
 *  write requests are refused the way the server refuses them; anything else gets "say it again". Sample data. */
import { DEMO_EXAMPLES, DEMO_FALLBACK, DEMO_REFUSALS, DEMO_REPLIES, DEMO_VOICE_LINE_ID } from "./demo-data";
import type { VoiceLang, VoiceReply } from "./types";

const norm = (q: string) => q.trim().replace(/\s+/g, " ").replace(/[?？¿。.!]+$/g, "").replace(/^¿/, "").toLowerCase();

const BYPASS = /\b(bypass|jumper|defeat|override|puente\w*|desativ\w*|burlar)\b|बायपास|bo qua|短接|旁路|绕过/i;
const SAFETY = /\b(guard|interlock|safety|e-?stop|light curtain|door switch|seguridad|segurança|enclavamiento)\b|सेफ्टी|an toan|an toàn|安全|联锁|光幕/i;

function forLine(r: VoiceReply, lineId: string, text: string): VoiceReply {
  const fix = (s: string) => s.split(`/lines/${DEMO_VOICE_LINE_ID}/`).join(`/lines/${encodeURIComponent(lineId)}/`);
  return { ...r, line_id: lineId, transcript: text, links: r.links.map((l) => ({ ...l, href: fix(l.href) })) };
}

export function mockVoice(lineId: string, text: string, lang: VoiceLang): VoiceReply {
  const key = norm(text);
  for (const l of [lang, ...(Object.keys(DEMO_REPLIES) as VoiceLang[])]) {
    const hit = Object.entries(DEMO_REPLIES[l] ?? {}).find(([q]) => norm(q) === key);
    if (hit) return forLine(hit[1], lineId, text);
  }
  if (BYPASS.test(text) && SAFETY.test(text)) return forLine(DEMO_REFUSALS[lang] ?? DEMO_REFUSALS.en, lineId, text);
  return forLine(DEMO_FALLBACK[lang] ?? DEMO_FALLBACK.en, lineId, text);
}

export function mockExamples(lang: VoiceLang): string[] {
  return DEMO_EXAMPLES[lang] ?? DEMO_EXAMPLES.en;
}
