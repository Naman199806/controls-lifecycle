/** Input checks (brief 153): pure helpers for the before-save notice and the after-import review.
 *  The rules live in Python (rules.input_checks); nothing here decides whether an entry is wrong. */
import type {
  InputCheckDecisionName, InputCheckRule, InputChecksDecision, InputChecksDecisionCounts, InputChecksDecisionIn,
  InputChecksFlag, InputChecksImport, InputChecksRow,
} from "./types";

export const LABEL = "Input checks";
export const NOTHING_BLOCKED = "A flag never blocks a save. You decide: keep the row, fix it, or leave it out of the impact number.";

export const DECISION_LABEL: Record<InputCheckDecisionName, string> = {
  keep: "Kept as it is",
  fix: "Fixed",
  exclude: "Left out of the impact number",
};

export const RULE_SHORT: Record<InputCheckRule, string> = {
  stop_too_long: "Longer than this line's stops",
  stop_overlap: "Overlaps another stop",
  stop_other_line: "Machine of another line",
  reading_outlier: "Far from the last 90 days",
  reading_physical: "Outside physical limits",
  count_above_rated: "Above the rated rate",
  end_before_start: "Ends before it starts",
};

/** The one sentence a form shows before saving; several flags on one entry join into one notice. */
export function beforeSaveText(flags: InputChecksFlag[]): string | null {
  if (!flags.length) return null;
  if (flags.length === 1) return flags[0].before_save;
  const parts = flags.map((f) => lowerIt(f.message));
  return `This looks unusual: ${parts.join(" Also, ")} Save anyway or fix it.`;
}

function lowerIt(m: string): string {
  return m.startsWith("It ") ? `it${m.slice(2)}` : m;
}

/** Flags grouped by the entry they belong to (the form's own ref), in the order they came. */
export function flagsByRef(flags: InputChecksFlag[]): Map<string, InputChecksFlag[]> {
  const out = new Map<string, InputChecksFlag[]>();
  for (const f of flags) out.set(f.ref, [...(out.get(f.ref) ?? []), f]);
  return out;
}

export function countDecisions(rows: InputChecksRow[]): InputChecksDecisionCounts {
  const c: InputChecksDecisionCounts = { undecided: 0, keep: 0, fix: 0, exclude: 0 };
  for (const r of rows) c[r.decision?.decision ?? "undecided"] += 1;
  return c;
}

/** What a fix corrects, in words, for the input label. */
export function fixLabel(row: Pick<InputChecksRow, "record_kind" | "value_unit">): string {
  switch (row.record_kind) {
    case "stop": return "Correct duration (min)";
    case "work_order": return "Correct downtime (min)";
    case "count": return "Correct count (parts)";
    default: return `Correct value${row.value_unit ? ` (${row.value_unit})` : ""}`;
  }
}

/** Null when the typed correction can be sent; otherwise why not. */
export function fixProblem(row: Pick<InputChecksRow, "record_kind" | "value">, text: string): string | null {
  const t = text.trim().replace(",", ".");
  if (!t) return "Type the correct value.";
  const v = Number(t);
  if (!Number.isFinite(v)) return "Type a number.";
  if (row.record_kind !== "reading" && v < 0) return "It cannot be below 0.";
  if ((row.record_kind === "count" || row.record_kind === "work_order") && !Number.isInteger(v)) return "Type a whole number.";
  if (row.value !== null && v === row.value) return "That is the value already stored.";
  return null;
}

export function decisionBody(
  imp: Pick<InputChecksImport, "kind" | "import_id">, row: InputChecksRow, decision: InputCheckDecisionName,
  valueText?: string, note?: string,
): InputChecksDecisionIn {
  return {
    record_kind: row.record_kind,
    record_id: row.record_id,
    decision,
    value: decision === "fix" ? Number((valueText ?? "").trim().replace(",", ".")) : null,
    rules: row.flags.map((f) => f.rule),
    note: note?.trim() || null,
    import_kind: imp.kind,
    import_id: imp.import_id,
  };
}

/** Offline: what the API would answer for a decision (a fix keeps the file's value as old_value). */
export function decideLocally(row: InputChecksRow, body: InputChecksDecisionIn, now = new Date()): InputChecksDecision {
  const prevFix = row.decision?.decision === "fix" ? row.decision.old_value : null;
  return {
    id: row.decision?.id ?? `local-${row.record_id}`,
    record_kind: row.record_kind,
    record_id: row.record_id,
    decision: body.decision,
    rules: body.rules ?? [],
    old_value: body.decision === "fix" ? (prevFix ?? row.value) : null,
    new_value: body.decision === "fix" ? (body.value ?? null) : null,
    note: body.note ?? null,
    decided_at: now.toISOString(),
  };
}

/** The import with one row's decision applied (and its value, for a fix or an undo of one). */
export function withDecision(imp: InputChecksImport, d: InputChecksDecision): InputChecksImport {
  const rows = imp.rows.map((r) => {
    if (r.record_id !== d.record_id) return r;
    let value = r.value;
    if (d.decision === "fix") value = d.new_value;
    else if (r.decision?.decision === "fix") value = r.decision.old_value;
    return { ...r, decision: d, value };
  });
  return { ...imp, rows, decisions: countDecisions(rows) };
}

export function formatValue(v: number | null, unit: string): string {
  if (v === null) return "—";
  const n = Number.isInteger(v) ? v.toLocaleString("en-US") : v.toLocaleString("en-US", { maximumFractionDigits: 2 });
  return unit ? `${n} ${unit}` : n;
}

export function importTitle(detail: string): string {
  switch (detail) {
    case "downtime": return "Stops";
    case "production": return "Production counts";
    case "work_orders": return "Work orders";
    case "process": return "Process readings";
    default: return detail;
  }
}

/** "12 rows checked, 4 flagged, 1 still to decide". */
export function importSummary(imp: Pick<InputChecksImport, "checked" | "flagged" | "decisions">): string {
  const left = imp.decisions.undecided;
  if (!imp.flagged) return `${imp.checked} rows checked, nothing looks unusual.`;
  return `${imp.checked} rows checked, ${imp.flagged} flagged, ${left ? `${left} still to decide` : "all decided"}.`;
}
