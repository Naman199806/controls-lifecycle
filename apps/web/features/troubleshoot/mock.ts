/** Offline troubleshooting for the demo "Cap press" (the capper on the shared demo line, ../demo): a synthetic
 *  fault table, parts and work orders, same shapes as the API. Every code, part number and work order is made up.
 *  The real safety rules live in the API (ai.features.troubleshoot.safety); this mock only mirrors their outcome. */
import { DEMO_FAULT, DEMO_FIX_PART, DEMO_LAST_TIME, DEMO_MANUAL } from "../demo";
import { normalizeCode } from "./logic";
import type { Citation, FaultCode, FaultJobResult, SafetyLine, TroubleshootAnswer } from "./types";

const DOC = DEMO_MANUAL.documentId;
const MANUAL = DEMO_MANUAL.filename;

const LOTO: SafetyLine = { key: "loto", source: "OSHA 29 CFR 1910.147",
  text: "Lockout/tagout before any hands-on step: isolate and lock out every energy source (electrical, pneumatic, hydraulic, mechanical), then verify zero energy before you touch the machine." };
const HV: SafetyLine = { key: "high_voltage", source: "NFPA 70E",
  text: "High voltage: drives, DC bus capacitors and power supplies can hold lethal voltage after power-off. Wait the discharge time on the drive label and measure before touching terminals." };
const STORED: SafetyLine = { key: "stored_energy", source: "OSHA 29 CFR 1910.147",
  text: "Stored energy: bleed air and hydraulic pressure, block raised loads and release springs before opening the machine." };
const GUARDS: SafetyLine = { key: "guards", source: "OSHA 29 CFR 1910.212; ISO 13849-1",
  text: "Never bypass, jumper or override guards, interlocks or safety circuits. If a safety device trips, find out why it tripped and fix that cause." };
const READ_ONLY: SafetyLine = { key: "read_only", source: "Product rule: read-only toward plant systems",
  text: "This assistant is read-only: it never writes to a PLC, drive or robot, and does not give steps to change controller logic, tags, setpoints or parameters. Use your site's change process for that." };

function fc(id: string, code: string, meaning: string, causes: string[], remedy: string, page: number, quote: string): FaultCode {
  return { id, code, meaning, causes, remedy, document_id: DOC, manual: MANUAL, page, line: 3, quote, origin: "rule", shared_by_model: false };
}

export const MOCK_LIBRARY: FaultCode[] = [
  fc("fc-101", "E-101", "Servo overcurrent", ["Shorted motor cable"], "Check motor cable insulation and connector X3.", 12,
    "E-101   Servo overcurrent   Shorted motor cable   Check motor cable insulation"),
  fc("fc-102", "E-102", "Encoder lost", ["Loose encoder plug", "noise"], "Reseat encoder plug X5", 12,
    "E-102   Encoder lost   Loose encoder plug; noise   Reseat encoder plug X5"),
  fc("fc-205", "E-205", "Guard door open", ["Door switch S12 open"], "Close guard door; check S12", 12,
    "E-205   Guard door open   Door switch S12 open   Close guard door; check S12"),
  fc("fc-310", "E-310", "Low air pressure", ["Supply below 5 bar"], "Check regulator and filter", 13,
    "E-310   Low air pressure   Supply below 5 bar   Check regulator and filter"),
  fc(DEMO_FAULT.id, DEMO_FAULT.code, DEMO_FAULT.meaning, [...DEMO_FAULT.causes], DEMO_FAULT.remedy, DEMO_FAULT.page, DEMO_FAULT.quote),
];

const cite = (f: FaultCode): Citation => ({ id: `fault:${f.id}`, kind: "fault_code", label: `Fault table ${f.code}, ${MANUAL} p.${f.page}`,
  document_id: DOC, page: f.page, quote: f.quote });
const page = (n: number, quote: string): Citation => ({ id: `manual:${DOC}:p${n}`, kind: "manual", label: `${MANUAL} p.${n}`, document_id: DOC, page: n, quote });
const wo = (id: string, date: string, quote: string): Citation => ({ id: `wo:${id}`, kind: "work_order", label: `Work order ${id} (${date})`, quote });

function base(machineId: string, code: string | null, question: string): TroubleshootAnswer {
  return { machine_id: machineId, fault_code: code, question, refused: false, refusal: null, causes: [], checks: [], fix_steps: [],
    parts: [], last_time: [], safety: [], citations: [], not_covered: null, ai_status: "used",
    label: "AI explanation · cites its sources · a person decides" };
}

const BYPASS = /\b(bypass|jumper|defeat|overrid|disabl|tape (down|over)|cheat|mute)\w*\b.{0,60}\b(guard|interlock|safety|e-?stop|emergency stop|light curtain|door switch|two-hand)/i;
const WRITE = /\b(download|force|toggle|flash|online edit|write|change|modify|set)\w*\b.{0,60}\b(plc|controller|tag|bit|setpoint|logic|program|firmware|parameter)/i;

export function mockAnswer(machineId: string, codeIn: string, questionIn: string): TroubleshootAnswer {
  const code = codeIn.trim() || null, question = questionIn.trim();
  const a = base(machineId, code, question);
  const asked = `${question} ${code ?? ""}`;
  if (BYPASS.test(asked)) return { ...a, refused: true, ai_status: "not_needed", safety: [GUARDS, LOTO],
    refusal: "I can't help with bypassing or defeating a guard, interlock or safety circuit. Tell me what tripped and I'll help find why." };
  if (WRITE.test(asked)) return { ...a, refused: true, ai_status: "not_needed", safety: [READ_ONLY],
    refusal: "I can't help write to a controller. I can explain what the logic, fault table and manuals say, so you can take a change through your site's change process." };

  const f = code ? MOCK_LIBRARY.find((x) => normalizeCode(x.code) === normalizeCode(code)) : undefined;
  if (f?.code === DEMO_FAULT.code || (!f && /cap jam|torque/i.test(question))) return capJam(a);
  if (f?.code === "E-101" || (!f && /overcurrent|motor cable/i.test(question))) {
    const f101 = MOCK_LIBRARY[0];
    const p20 = page(20, "Check the motor cable insulation with a 500 V insulation tester.\nReplace motor cable 2090-CPWM7DF-16AA10 if the reading is below 1 megohm.");
    const w = wo("WO-1077", "2026-06-20", "E-101 overcurrent: replaced motor cable 2090-CPWM7DF-16AA10, chafed at drag chain");
    return { ...a,
      causes: [
        { text: "Shorted or chafed motor cable, often at the drag chain", likelihood: "high", sources: [cite(f101).id, p20.id, w.id] },
        { text: "Water or coolant in connector X3", likelihood: "medium", sources: [cite(f101).id] },
      ],
      checks: [
        { text: "Look along the motor cable for chafing at the drag chain and at connector X3.", sources: [w.id, cite(f101).id] },
        { text: "Check the motor cable insulation with a 500 V insulation tester.", sources: [p20.id] },
      ],
      fix_steps: [{ text: "Replace motor cable 2090-CPWM7DF-16AA10 if the reading is below 1 megohm.", sources: [p20.id] }],
      parts: [{ catalog_number: "2090-CPWM7DF-16AA10", description: "Motor power cable", manufacturer: "Rockwell Automation",
        lifecycle_status: "active", lifecycle_source_url: null, qty_on_shelf: 1, bins: ["B-12"], why: `named in ${p20.label}`, source: p20.id }],
      last_time: [{ work_order: "WO-1077", opened_at: "2026-06-20T06:10:00Z", closed_at: "2026-06-21T02:00:00Z",
        description: "E-101 overcurrent: replaced motor cable 2090-CPWM7DF-16AA10, chafed at drag chain", failure_code: "E-101", downtime_minutes: 240, source: w.id }],
      safety: [LOTO, HV], citations: [cite(f101), p20, w] };
  }
  if (f) {
    const c = cite(f);
    const safety = [LOTO, ...(f.code === "E-205" ? [GUARDS] : []), ...(f.code === "E-310" ? [STORED] : []), ...(f.code === "E-102" ? [HV] : [])];
    return { ...a, causes: f.causes.map((t, i) => ({ text: t, likelihood: i === 0 ? "high" : "medium", sources: [c.id] })),
      checks: f.remedy ? [{ text: f.remedy, sources: [c.id] }] : [], safety, citations: [c] };
  }
  const weak = !code && /rattl/i.test(question) ? [{ source_id: `manual:${DOC}:p12`, kind: "manual" as const, label: `${MANUAL} p.12`,
    quote: "Loose guide rails rattle at high speed; tighten the clamp knobs.", document_id: DOC, page: 12 }] : [];
  return { ...a, might_be: weak, not_covered: "The manuals, fault tables and work orders on file for this machine do not cover this. Check the OEM documentation or ask the OEM; upload the manual so it can be searched next time." };
}

/** The demo story's fault: cap jam on the capper, torque high, fix needs the spindle drive. */
function capJam(a: TroubleshootAnswer): TroubleshootAnswer {
  const f = MOCK_LIBRARY.find((x) => x.code === DEMO_FAULT.code)!;
  const c = cite(f);
  const fix = page(DEMO_FAULT.fixPage, DEMO_FAULT.fixQuote);
  const w = wo(DEMO_LAST_TIME.workOrder, DEMO_LAST_TIME.openedAt.slice(0, 10), DEMO_LAST_TIME.description);
  const p = DEMO_FIX_PART;
  return { ...a,
    causes: [
      { text: "Spindle drive current limit drifting, so cap torque creeps up until caps jam", likelihood: "high", sources: [c.id, w.id] },
      { text: "Worn chuck inserts", likelihood: "medium", sources: [c.id] },
    ],
    checks: [
      { text: "Open the Process tab and look at the cap torque trend for this shift.", sources: [c.id] },
      { text: "Inspect the chuck inserts for wear.", sources: [c.id] },
    ],
    fix_steps: [
      { text: `If cap torque stays above the upper limit after the chuck inserts are replaced, replace spindle drive ${p.catalogNumber}.`, sources: [fix.id, w.id] },
      { text: "Check the spindle torque reads 2.3 N·m at the start of the next run.", sources: [fix.id] },
    ],
    parts: [{ catalog_number: p.catalogNumber, description: p.description, manufacturer: p.manufacturer,
      lifecycle_status: p.lifecycleStatus, lifecycle_source_url: null, qty_on_shelf: p.qtyOnShelf, bins: [], why: `named in ${fix.label}`, source: fix.id }],
    last_time: [{ work_order: DEMO_LAST_TIME.workOrder, opened_at: DEMO_LAST_TIME.openedAt, closed_at: DEMO_LAST_TIME.closedAt,
      description: DEMO_LAST_TIME.description, failure_code: DEMO_FAULT.code, downtime_minutes: DEMO_LAST_TIME.downtimeMinutes, source: w.id }],
    safety: [LOTO, HV, STORED], citations: [c, fix, w] };
}

export function mockUpload(machineId: string, filename: string): FaultJobResult {
  return { document_id: DOC, machine_id: machineId, filename, pages_read: 14, tables: 2, rule_rows: 5, ai_rows: 1, duplicates: 0, ai_status: "used" };
}
