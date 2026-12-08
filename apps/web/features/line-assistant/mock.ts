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

export function mockAsk(lineId: string, question: string): LineAnswer {
  const key = norm(question);
  const hit = Object.entries(DEMO_ANSWERS).find(([q]) => norm(q) === key);
  if (hit) return forLine(hit[1], lineId, question);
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
