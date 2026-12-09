/** Offline stand-in for the answer-accuracy API (no API configured). It imitates rules.answer_checks on the demo
 *  machine's files so the screens can be seen; the real checks run on the server. */
import type { AnswerCheck, CheckIn, CheckResult, FeedbackOut, RawCitation, Verdict } from "@/components/answers/types";
import type { LineAccuracy } from "./types";

export const MOCK_PROGRAM: Record<string, number> = { "mainprogram/faults": 9, "mainprogram/hmi": 4, "capper/torque": 14 };
export const MOCK_MANUAL_PAGES = 16;
export const MOCK_STOCK: Record<string, { qty: number; bins: string[] }> = {
  "2090-CPWM7DF-16AA10": { qty: 1, bins: ["B-12"] },
  "2198-H008-ERS": { qty: 0, bins: ["C-04"] },
  "42EF-P2MPB-F4": { qty: 3, bins: ["A-03"] },
};
const SOURCE = "Answer checks answer-checks-1.0.0 (packages/rules/src/rules/answer_checks.py)";
const VERIFY = "Verify before acting: check the cited rung, page or part yourself and follow your plant's lockout procedure before you change anything on the machine.";
const ACTION = /\b(replace|swap|reset|adjust|tighten|loosen|set|change|install|remove|disconnect|force|bypass|jumper|download|edit|calibrate|restart|reboot|clear|lubricate|align|reseat)\b/i;
const RUNG = /^\s*([^/]+?)\s*\/\s*(\S+?)\s+(rung|line)\s+(\d+)\s*$/i;

function norm(s: string): string {
  return s.toLowerCase().replace(/[^0-9a-z]+/g, " ").trim();
}

function result(c: RawCitation, kind: CheckResult["kind"], status: CheckResult["status"], message: string,
  open: CheckResult["open"], qty?: number): CheckResult {
  const rule = { rung: "RUNG-EXISTS-1", manual: "MANUAL-PAGE-1", part: "STOREROOM-PART-1", work_order: "WORK-ORDER-1", other: "NOT-CHECKABLE-1" }[kind];
  return { citation_id: c.id ?? c.citation ?? c.label ?? "", kind, label: c.label ?? c.citation ?? c.id ?? "", status, message,
    rule, source: SOURCE, open, qty_on_hand: qty ?? null };
}

export function mockCheckOne(c: RawCitation): CheckResult {
  const id = c.id ?? c.citation ?? "";
  const kind = (c.kind ?? "").toLowerCase();
  const rung = RUNG.exec(c.citation ?? id);
  if (rung || kind === "plc" || kind === "rung" || id.startsWith("plc:")) {
    const [prog, rout] = rung ? [rung[1], rung[2]] : (id.replace(/^plc:/, "").split("/") as [string, string]);
    const n = rung ? Number(rung[4]) : c.number ?? null;
    const open = { kind: "rung", program: prog, routine: rout, number: n, bins: [] };
    const last = MOCK_PROGRAM[`${prog}/${rout}`.toLowerCase()];
    if (last == null) return result(c, "rung", "not_verified", `Could not verify: routine ${prog}/${rout} is not in the program on file.`, open);
    if (n == null) return result(c, "rung", "verified", `Routine ${prog}/${rout} is in the program on file (${last + 1} rungs).`, open);
    if (n > last) return result(c, "rung", "not_verified", `Could not verify: ${prog}/${rout} has no rung ${n} (last is rung ${last}).`, open);
    return result(c, "rung", "verified", `${prog}/${rout} rung ${n} is in the program on file.`, open);
  }
  if (kind === "manual" || kind === "fault_code" || id.startsWith("manual:")) {
    const m = /^manual:([^:]+):p(\d+)$/.exec(id);
    const doc = c.document_id ?? m?.[1] ?? null, page = c.page ?? (m ? Number(m[2]) : null);
    const open = { kind: "manual", document_id: doc, page, bins: [] };
    if (!doc || page == null) return result(c, "manual", "not_verified", "Could not verify: the citation does not name a manual and page.", open);
    if (page > MOCK_MANUAL_PAGES) return result(c, "manual", "not_verified", `Could not verify: the manual has ${MOCK_MANUAL_PAGES} pages; there is no page ${page}.`, open);
    if (c.quote && /bypass|jumper/i.test(c.quote)) return result(c, "manual", "not_verified", `Could not verify: page ${page} of the manual does not contain the quoted text.`, open);
    return result(c, "manual", "verified", c.quote ? `Page ${page} of the manual contains the quoted text.` : `Page ${page} is in the manual (no text was quoted to compare).`, open);
  }
  if (kind === "part" || id.startsWith("part:")) {
    const cat = (c.catalog_number ?? id.replace(/^part:/, "")).toUpperCase();
    const s = MOCK_STOCK[cat];
    if (!s) return result(c, "part", "not_verified", `Could not verify: ${cat} is not in the storeroom list.`, { kind: "part", catalog_number: cat, bins: [] });
    const where = s.bins.length ? ` (bin ${s.bins.join(", ")})` : "";
    return result(c, "part", "verified", `${cat} is in the storeroom list: ${s.qty} on hand${where}.`, { kind: "part", catalog_number: cat, bins: s.bins }, s.qty);
  }
  if (kind === "work_order" || id.startsWith("wo:")) {
    const wo = id.replace(/^wo:/, "");
    return result(c, "work_order", "verified", `Work order ${wo} is in this machine's history.`, { kind: "work_order", work_order: wo, bins: [] });
  }
  return result(c, "other", "not_checked", "Not checked: a machine record has nothing to compare against.", { kind: "other", bins: [] });
}

interface Stored { a: AnswerCheck; key: string; verdict: Verdict | null; whatWrong: string | null }
const answers = new Map<string, Stored>();
let seq = 0;

function keyOf(b: CheckIn): string {
  const ids = b.citations.map((c) => c.id ?? c.citation ?? "").sort().join("|");
  return [b.feature, b.machine_id ?? "", norm(b.question), norm(b.answer_text), ids].join("#");
}

export function mockCheck(b: CheckIn, now = new Date()): AnswerCheck {
  const results = b.citations.map(mockCheckOne);
  const checked = results.filter((r) => r.status !== "not_checked");
  const ok = checked.filter((r) => r.status === "verified").length, bad = checked.length - ok;
  const summary = !results.length ? "Could not verify: this answer cites no sources."
    : !checked.length ? "Could not verify: none of the cited sources can be checked against your files."
    : bad ? `Could not verify: ${bad} of ${checked.length} cited sources did not check out.`
    : `All ${checked.length} cited sources checked against your files.`;
  const key = keyOf(b);
  const before = [...answers.values()].find((s) => s.key === key && s.verdict === "wrong");
  const changes = ACTION.test(b.answer_text);
  const a: AnswerCheck = {
    id: `mock-answer-${++seq}`, feature: b.feature, machine_id: b.machine_id, line_id: "line-1", question: b.question,
    answer_text: b.answer_text, results, citation_count: results.length, verified_count: ok, all_verified: checked.length > 0 && bad === 0,
    summary, checks_version: "answer-checks-1.0.0", changes_machine: changes, verify_before_acting: changes ? VERIFY : null,
    verdict: null, my_verdict: null, created_at: now.toISOString(), offered: !before,
    wrong_before: before ? { answer_id: before.a.id, what_wrong: before.whatWrong, at: now.toISOString() } : null,
    label: "Citations checked by fixed rules · a person decides",
  };
  answers.set(a.id, { a, key, verdict: null, whatWrong: null });
  return a;
}

export function mockFeedback(answerId: string, verdict: Verdict, whatWrong: string | null): FeedbackOut {
  const s = answers.get(answerId);
  if (!s) throw new Error("answer not found");
  const reason = whatWrong?.trim() || null;
  s.verdict = verdict; s.whatWrong = reason;
  const correction = verdict === "wrong" && reason && s.a.machine_id ? `mock-correction-${answerId}` : null;
  return {
    answer: { ...s.a, verdict, my_verdict: verdict }, verdict, what_wrong: reason, correction_id: correction,
    correction_note: correction ? "Filed as a correction for review on the machine's knowledge page."
      : verdict === "wrong" ? "Add what was wrong to file a correction for review." : null,
  };
}

/** Eight weeks of a pilot line, plus whatever was rated on this page. */
export function mockAccuracy(lineId: string): LineAccuracy {
  const base = [
    ["2026-10-19", 6, 4, 4, 2, 1, 1], ["2026-10-26", 9, 6, 6, 3, 2, 1], ["2026-11-02", 11, 8, 9, 6, 2, 1],
    ["2026-11-09", 14, 11, 10, 7, 2, 1], ["2026-11-16", 12, 10, 9, 7, 1, 1], ["2026-11-23", 15, 13, 12, 10, 1, 1],
    ["2026-11-30", 17, 15, 13, 11, 1, 1], ["2026-12-07", 8, 7, 5, 4, 1, 0],
  ] as const;
  const live = [...answers.values()];
  const extra = { answers: live.length, verified: live.filter((s) => s.a.all_verified).length,
    right: live.filter((s) => s.verdict === "right").length, wrong: live.filter((s) => s.verdict === "wrong").length,
    partly: live.filter((s) => s.verdict === "partly").length };
  const rows = base.map(([period, n, v, rated, right, wrong, partly], i) => {
    const last = i === base.length - 1;
    return { period, answers: n + (last ? extra.answers : 0), all_verified: v + (last ? extra.verified : 0),
      rated: rated + (last ? extra.right + extra.wrong + extra.partly : 0), right: right + (last ? extra.right : 0),
      wrong: wrong + (last ? extra.wrong : 0), partly: partly + (last ? extra.partly : 0) };
  });
  const sum = (k: keyof (typeof rows)[number]) => rows.reduce((t, r) => t + (r[k] as number), 0);
  const tot = { answers: sum("answers"), all_verified: sum("all_verified"), rated: sum("rated"), right: sum("right"), wrong: sum("wrong"), partly: sum("partly") };
  const share = (n: number, d: number) => (d ? Math.round((n / d) * 10000) / 10000 : null);
  const trend = rows.map((r) => ({ period: r.period, answers: r.answers, rated: r.rated, share_right: share(r.right, r.rated), share_verified: share(r.all_verified, r.answers) }));
  const rated = trend.filter((t) => t.share_right != null);
  const delta = rated.length >= 2 ? (rated.at(-1)!.share_right ?? 0) - (rated.at(-2)!.share_right ?? 0) : null;
  const sr = share(tot.right, tot.rated), sv = share(tot.all_verified, tot.answers);
  const p = (x: number | null) => (x == null ? "n/a" : `${Math.round(x * 100)}%`);
  const ev = sv == null ? null : Math.round(sv * 1000) / 10;
  return {
    line_id: lineId, weeks: 12, ...tot, share_right: sr, share_verified: sv,
    direction: delta == null ? "not_enough_data" : Math.abs(delta) < 0.05 ? "flat" : delta > 0 ? "up" : "down",
    headline: `${p(sr)} of rated answers marked right (${tot.right} of ${tot.rated}); ${p(sv)} of answers had every citation verified (${tot.all_verified} of ${tot.answers}).`,
    trend, source: SOURCE,
    pilot_evidence: { criterion: "cited_answers_verified", label: "Cited answers verified: share of answers with every citation checked against the plant's files",
      value: ev, text: ev == null ? "No cited answers yet." : `${ev}% of answers had every citation verified (${tot.all_verified} of ${tot.answers}).` },
  };
}

export function resetMockAnswers(): void {
  answers.clear();
  seq = 0;
}
