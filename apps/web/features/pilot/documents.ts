/** The case-study draft and LOI pack for the offline page (brief 278): the web mirror of `reports.pilot_proof`, built in the
 *  browser with no library. Approved numbers only; quotes are blanks the customer fills in; the customer name is off by
 *  default; no logo, no price. The API's PDF and DOCX come from the Python templates. */
import type { Snapshot } from "./types";

export interface Block { heading: string; paragraphs: string[]; page_break_before?: boolean }

export const ANONYMOUS_PLANT = "A pilot plant";
export const QUOTE_BLANK = "[Quote: to be written by the customer, in their own words]";
export const BLANK = "______________________________";
export const READ_ONLY = "Racklore reads exports and data from your systems and never writes to a PLC, MES or CMMS.";
export const CASE_STUDY_FOOTER = "Draft built from numbers the plant manager approved. Quotes are the customer's own words.";
export const LOI_PACK_FOOTER = "Non-binding letter of intent. Not a contract. Review with your counsel.";
const COMPANY = "Racklore";

const num = (v: number) => v.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

export function caseStudyBlocks(snaps: Snapshot[], o: { plantName?: string; showName?: boolean; window?: [string, string] } = {}): Block[] {
  if (!snaps.length) throw new Error("No approved lines: a case study uses approved numbers only.");
  const named = Boolean(o.showName && o.plantName?.trim());
  const who = named ? (o.plantName ?? "").trim() : ANONYMOUS_PLANT;
  const total = snaps.reduce((a, s) => a + s.recovered_minutes, 0);
  const weeks = snaps.reduce((a, s) => a + s.clean_weeks, 0);
  const win = o.window ? ` from ${o.window[0]} to ${o.window[1]}` : "";
  const label = (s: Snapshot, i: number) => (named ? s.name : `Line ${i + 1}`);
  return [
    { heading: `${who}: pilot results (draft)`, paragraphs: [`Over ${plural(snaps.length, "approved line")}${win}, the pilot recovered ${num(total)} minutes of downtime against a baseline fixed before go-live, counting ${plural(weeks, "clean week")}.`] },
    { heading: "Approved numbers", paragraphs: snaps.map((s, i) =>
      `${label(s, i)}: ${num(s.recovered_minutes)} minutes recovered over ${plural(s.clean_weeks, "clean week")} (baseline ${num(s.baseline_weekly_minutes)} minutes of stops per week; ${s.flagged_weeks} flagged week${s.flagged_weeks === 1 ? "" : "s"} left out). ${s.confidence_words}`) },
    { heading: "How these numbers were made", paragraphs: ["Each line's baseline was locked before go-live. A week counts only when production volume stayed within 20% of the baseline and the line was not down for other reasons; other weeks are listed and left out. The numbers come from fixed rules, not from AI, and each line's plant manager approved or disputed them."] },
    { heading: "In the customer's words", paragraphs: ["What was the problem before the pilot?", QUOTE_BLANK, "What changed on the floor?", QUOTE_BLANK, "Would you recommend it to another plant, and why?", QUOTE_BLANK] },
    { heading: "Sign-off", paragraphs: snaps.map((s, i) => `${label(s, i)}: approved by ${named ? `${s.approved_by}, ${s.approved_role}` : `the ${s.approved_role.toLowerCase()}`} on ${s.approved_at.slice(0, 10)}.`) },
    { heading: "About this draft", paragraphs: [READ_ONLY, named ? "The customer name is shown because it was switched on for this draft. No logo is included." : "No logo is included. Add the customer's name or logo only with their written permission."] },
  ];
}

export interface Criterion { label: string; target: string; found: string }

export function loiPackBlocks(o: { plantName?: string; lines?: string[]; pilotStart?: string; criteria?: Criterion[]; nextStep?: string } = {}): Block[] {
  const plant = o.plantName?.trim() || BLANK;
  const scope = (o.lines ?? []).map((l) => l.trim()).filter(Boolean).join(", ") || BLANK;
  const crit = (o.criteria ?? []).map((c) => `${c.label}: target ${c.target}; found so far ${c.found || "not measured yet"}.`);
  return [
    { heading: "Pilot one-pager", paragraphs: [`Plant: ${plant}`, `Scope: ${scope}`, `Pilot start: ${o.pilotStart?.trim() || BLANK}`, READ_ONLY] },
    { heading: "Success criteria", paragraphs: crit.length ? crit : ["Success criteria: agree with the plant manager before the pilot starts."] },
    { heading: "Next step", paragraphs: [o.nextStep?.trim() || "Review the approved results together, then agree the next stage in writing."] },
    { heading: "Letter of intent (template)", page_break_before: true, paragraphs: [`This letter records that ${plant} intends to continue with ${COMPANY} after the pilot described above, if the success criteria are met. It is not a contract and binds neither side until a definitive agreement is signed.`] },
    { heading: "Commercial terms (to be agreed and filled in by both sides)", paragraphs: [`Term of the agreement: ${BLANK}`, `Price: ${BLANK}`, `Billing and payment: ${BLANK}`, `Start date: ${BLANK}`, `Who may see the results (internal, investors, public): ${BLANK}`] },
    { heading: "Signatures", paragraphs: [`For ${plant}   Name: ${BLANK}   Title: ${BLANK}   Signature: ${BLANK}   Date: ${BLANK}`, `For ${COMPANY}   Name: ${BLANK}   Title: ${BLANK}   Signature: ${BLANK}   Date: ${BLANK}`] },
  ];
}

// ---- file builders ---------------------------------------------------------------------------------

const ascii = (s: string) => s.replace(/[^\x20-\x7e]/g, (c) => (c === "·" || c === "–" || c === "—" ? "-" : "?")).replace(/([\\()])/g, "\\$1");

function wrap(text: string, max: number): string[] {
  const out: string[] = [];
  let line = "";
  for (const w of text.split(/\s+/)) {
    if (line && line.length + 1 + w.length > max) { out.push(line); line = w; } else line = line ? `${line} ${w}` : w;
  }
  if (line) out.push(line);
  return out.length ? out : [""];
}

interface Ln { text: string; size: number; bold: boolean; newPage: boolean }

/** A valid Letter-size PDF (Helvetica text only), one page per `page_break_before` and more when a page fills. */
export function buildPdf(blocks: Block[], footer: string): Uint8Array {
  const lines: Ln[] = [];
  blocks.forEach((b, i) => {
    const big = i === 0 || b.page_break_before;
    wrap(b.heading, big ? 62 : 80).forEach((t, j) => lines.push({ text: t, size: big ? 15 : 11, bold: true, newPage: j === 0 && !!b.page_break_before }));
    for (const p of b.paragraphs) wrap(p, 95).forEach((t) => lines.push({ text: t, size: 9.5, bold: false, newPage: false }));
    lines.push({ text: "", size: 6, bold: false, newPage: false });
  });
  const pages: string[] = [];
  let body: string[] = [], y = 0;
  const flush = () => { if (body.length) pages.push(body.join("\n")); body = []; };
  const start = () => { y = 750; };
  start();
  for (const l of lines) {
    if (l.newPage || y < 60) { flush(); start(); }
    y -= l.size + 4;
    if (l.text) body.push(`BT /${l.bold ? "F2" : "F1"} ${l.size} Tf 1 0 0 1 50 ${y} Tm (${ascii(l.text)}) Tj ET`);
  }
  flush();
  if (!pages.length) pages.push("");
  const foot = `BT /F1 8 Tf 1 0 0 1 50 30 Tm (${ascii(footer)}) Tj ET`;
  const objs: string[] = ["<< /Type /Catalog /Pages 2 0 R >>", `<< /Type /Pages /Kids [${pages.map((_, i) => `${5 + 2 * i} 0 R`).join(" ")}] /Count ${pages.length} >>`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"];
  pages.forEach((p, i) => {
    const stream = `${p}\n${foot}`;
    objs.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents ${6 + 2 * i} 0 R /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>`);
    objs.push(`<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`);
  });
  let out = "%PDF-1.4\n";
  const offs: number[] = [];
  objs.forEach((o, i) => { offs.push(out.length); out += `${i + 1} 0 obj\n${o}\nendobj\n`; });
  const xref = out.length;
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n${offs.map((o) => `${String(o).padStart(10, "0")} 00000 n \n`).join("")}`;
  out += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Uint8Array.from(out, (c) => c.charCodeAt(0) & 0xff);
}

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** A Word-openable document (HTML in a .doc), so a plant's counsel or marketing can edit the blanks. */
export function buildWordHtml(blocks: Block[], footer: string): string {
  const body = blocks.map((b, i) =>
    `${b.page_break_before ? '<br clear="all" style="page-break-before:always">' : ""}<h${i === 0 || b.page_break_before ? 1 : 2}>${esc(b.heading)}</h${i === 0 || b.page_break_before ? 1 : 2}>${b.paragraphs.map((p) => `<p>${esc(p)}</p>`).join("")}`).join("");
  return `<html xmlns:w="urn:schemas-microsoft-com:office:word"><head><meta charset="utf-8"><title>Pilot document</title></head><body style="font-family:Arial,sans-serif;font-size:10pt">${body}<p style="color:#556171;font-size:8pt">${esc(footer)}</p></body></html>`;
}

export const blocksText = (blocks: Block[]) => blocks.map((b) => `${b.heading}\n${b.paragraphs.join("\n")}`).join("\n\n");
