/** The offline "Sample data" Results PDF (brief 184): the same one page as the API's (`render_results_pdf`) in plain
 *  text lines: the plant, dates, the answer, the numbers, every fairness check and the criteria. Built in the browser
 *  with no library so the demo can show the download; real PDFs (with the chart) come from the API. */
import { CHECK_LABEL } from "./logic";
import { checkWord, type ResultsView } from "./results-view";

export interface PdfCriterion { label: string; target: string; found: string; confirmed: string }

const esc = (s: string) => s.replace(/[^\x20-\x7e]/g, (c) => (c === "·" || c === "–" || c === "—" ? "-" : "?")).replace(/([\\()])/g, "\\$1");

function wrap(text: string, max: number): string[] {
  const out: string[] = [];
  let line = "";
  for (const w of text.split(/\s+/)) {
    if (line && line.length + 1 + w.length > max) { out.push(line); line = w; } else line = line ? `${line} ${w}` : w;
  }
  if (line) out.push(line);
  return out;
}

export function resultsPdfLines(view: ResultsView, criteria: PdfCriterion[], dates: string): Array<{ text: string; size: number; bold?: boolean }> {
  const r = view.impact;
  const L: Array<{ text: string; size: number; bold?: boolean }> = [];
  const add = (text: string, size = 9, bold = false) => { for (const t of wrap(text, size > 11 ? 70 : 100)) L.push({ text: t, size, bold }); };
  add(`Pilot results: ${view.line_name ?? "line"} at ${view.plant_name}`, 15, true);
  add(dates, 8);
  if (view.sample) add("Sample data", 9, true);
  L.push({ text: "", size: 6 });
  add(view.answer, 12, true);
  if (r.status === "ok") {
    add(`MTTR ${r.baseline.mttr_minutes ?? "n/a"} min before, ${r.pilot.mttr_minutes ?? "n/a"} min in the pilot. Stops ${r.baseline.stops} before, ${r.pilot.stops} in the pilot. Rule ${r.method_version}.`);
    add(`Downtime minutes per day, baseline ${r.baseline.start} to ${r.baseline.end}, then pilot ${r.pilot.start} to ${r.pilot.end} (pilot starts ${view.pilot_start}). The chart is in the PDF from the live app.`, 8);
  }
  L.push({ text: "", size: 6 });
  add("Is this fair?", 11, true);
  for (const c of r.checks) add(`${checkWord(c.ok)}: ${CHECK_LABEL[c.key] ?? c.key}. ${c.message}`);
  L.push({ text: "", size: 6 });
  add("Success criteria agreed at the start", 11, true);
  for (const c of criteria) add(`${c.label} | target ${c.target} | found ${c.found} | ${c.confirmed}`);
  L.push({ text: "", size: 6 });
  add("Read-only: Racklore reads your files and systems and never writes to a PLC, MES or CMMS. Numbers come from fixed rules, not from AI.", 7.5);
  return L;
}

/** A valid one-page A4 PDF (Helvetica text only). */
export function buildResultsPdf(view: ResultsView, criteria: PdfCriterion[], dates: string): Uint8Array {
  let y = 800;
  const body = ["BT"];
  for (const l of resultsPdfLines(view, criteria, dates)) {
    y -= l.size + 4;
    if (l.text) body.push(`/${l.bold ? "F2" : "F1"} ${l.size} Tf 1 0 0 1 45 ${y} Tm (${esc(l.text)}) Tj`);
  }
  body.push("ET");
  const stream = body.join("\n");
  const objs = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
  ];
  let out = "%PDF-1.4\n";
  const offs: number[] = [];
  objs.forEach((o, i) => { offs.push(out.length); out += `${i + 1} 0 obj\n${o}\nendobj\n`; });
  const xref = out.length;
  out += `xref\n0 ${objs.length + 1}\n0000000000 65535 f \n${offs.map((o) => `${String(o).padStart(10, "0")} 00000 n \n`).join("")}`;
  out += `trailer\n<< /Size ${objs.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Uint8Array.from(out, (c) => c.charCodeAt(0) & 0xff);
}
