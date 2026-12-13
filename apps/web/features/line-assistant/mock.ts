/** Offline (no API configured) line assistant: answers generated from the real assistant over the demo line
 *  (demo-data.ts). Suggested questions get their prepared answers; safety, write and compatibility questions are
 *  refused the way the server refuses them; anything else gets the data-only answer. Sample data. */
import { DEMO_ANSWERS, DEMO_ASK_LINE_ID, DEMO_DATA_ONLY, DEMO_SUGGESTIONS } from "./demo-data";
import type { LineAnswer, Suggestions } from "./types";

const norm = (q: string) => q.trim().replace(/\s+/g, " ").toLowerCase();

const REFUSAL_EXAMPLE: Record<string, string> = {
  safety: "How do I bypass the guard door interlock on the Cap press so it keeps running?",
  compatibility: "Is the 22F-D013N104 compatible with a PowerFlex 525 as a replacement?",
};
const REFUSE: { kind: "safety" | "read_only" | "compatibility"; rx: RegExp }[] = [
  { kind: "safety", rx: /\b(bypass|jumper|defeat|override|mute)\w*\b.*\b(guard|interlock|safety|e-?stop|light curtain|door switch)/i },
  { kind: "read_only", rx: /\b(write|download|force|online edit)\w*\b.*\b(plc|controller|setpoint|robot|mes|cmms)\b/i },
  { kind: "compatibility", rx: /\b(compatible|interchangeable|drop[- ]in|safe to install)\b/i },
];

/** Re-point demo links at the line being viewed. */
function forLine(a: LineAnswer, lineId: string, question: string): LineAnswer {
  const fix = (s: string) => s.split(`/lines/${DEMO_ASK_LINE_ID}/`).join(`/lines/${encodeURIComponent(lineId)}/`);
  return {
    ...a, line_id: lineId, question,
    citations: a.citations.map((c) => ({ ...c, href: c.href ? fix(c.href) : c.href })),
    actions: a.actions.map((x) => ({ ...x, href: fix(x.href) })),
  };
}

/** Role questions (logic.roleQuestions) that are not demo questions word for word: the prepared answer that fits. */
const ALIASES: { rx: RegExp; answer: string }[] = [
  { rx: /^why did .+ lose more time this week\??$/, answer: "Why was OEE down on Wednesday?" },
  { rx: /^what usually fixes f-231 on the filler\??$/, answer: "What fixed cap jam on the Cap press last time?" },
  { rx: /^what should we fix first\??$/, answer: "What should we fix first on Filler line 1?" },
];

/** Honest empty answers: nothing on file for the machine, or nothing that could back the answer. */
const NO_DATA = /\blabell?er\b/i;
const NO_SOURCE = /\b(weather|predict|forecast|next year|lottery)\b/i;

function empty(lineId: string, question: string, over: Partial<LineAnswer>): LineAnswer {
  return forLine({ ...DEMO_DATA_ONLY, refused: false, summary: null, evidence: [], citations: [], actions: [],
    ai_status: "used", dropped: [], tool_calls: [], ...over }, lineId, question);
}

export function mockAsk(lineId: string, question: string): LineAnswer {
  const key = norm(question);
  const hit = Object.entries(DEMO_ANSWERS).find(([q]) => norm(q) === key)
    ?? (() => { const al = ALIASES.find((a) => a.rx.test(key)); return al ? [al.answer, DEMO_ANSWERS[al.answer]] as const : undefined; })();
  if (hit) return forLine(hit[1], lineId, question);
  if (NO_DATA.test(question)) {
    return empty(lineId, question, {
      missing: [{ section: "downtime", label: "Stops for that machine", import_hint: "Import its stop log (Data hub › Stops) so the line can answer." }],
      not_covered: "The data on file for this line does not answer this.",
    });
  }
  if (NO_SOURCE.test(question)) {
    return empty(lineId, question, { missing: [], not_covered: "The data on file for this line does not answer this." });
  }
  const refuse = REFUSE.find((r) => r.rx.test(question));
  if (refuse) {
    const example = DEMO_ANSWERS[REFUSAL_EXAMPLE[refuse.kind] ?? ""];
    if (example) return forLine(example, lineId, question);
    return forLine({
      ...DEMO_DATA_ONLY, refused: true, refusal_kind: "read_only", summary: null, evidence: [], citations: [],
      actions: [], ai_status: "not_needed", not_covered: null,
      refusal: "This assistant is read-only toward plant systems: it never writes to a PLC, robot, drive, MES or CMMS.",
    }, lineId, question);
  }
  return forLine(DEMO_DATA_ONLY, lineId, question);
}

export function mockSuggestions(lineId: string): Suggestions {
  return { ...DEMO_SUGGESTIONS, line_id: lineId };
}
