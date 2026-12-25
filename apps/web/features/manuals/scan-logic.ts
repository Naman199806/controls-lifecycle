/** What the manual screens say about scanned pages (brief 332). Apart from ./logic so other pages do not load it. */
import type { Manual, ManualJobResult } from "./types";

/** Said after an upload that has pages which are only pictures. */
export function scanLines(r: ManualJobResult): string[] {
  const out: string[] = [];
  const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;
  if (r.scan_pages) {
    const all = (r.text_pages ?? 0) + r.scan_pages;
    out.push(`${r.text_pages ?? 0} of ${all} pages have text. ${n(r.scan_pages, "page is a picture (a scan)", "pages are pictures (scans)")}.`);
    out.push(r.scan_state === "unavailable"
      ? "This server has no OCR program, so the pictures were not read. Add parts and fault codes by hand below."
      : "The pictures are read a few pages at a time; progress is under Manuals below. You can leave this page and come back.");
  }
  return out;
}

/** What a manual's pages are: how many have text, how many are pictures, and how far those are read. Null when
 *  it was uploaded before pages were counted. */
export function scanSummary(m: Manual): string | null {
  if (m.text_pages == null) return null;
  const scans = m.scan_pages ?? 0;
  if (!scans) return `All ${m.page_count ?? m.text_pages} pages have text.`;
  const head = `${m.text_pages} pages with text, ${scans} pictures (scans)`;
  const failed = m.scan_failed ? ` ${m.scan_failed} could not be read.` : "";
  if (m.scan_state === "unavailable") return `${head}. Not read: this server has no OCR program.`;
  if (m.scan_state === "done") return `${head}. All read.${failed}`;
  if (m.scan_stalled) return `${head}. Reading stopped at ${m.scan_done ?? 0} of ${scans}.${failed}`;
  return `${head}. Reading ${m.scan_done ?? 0} of ${scans}.${failed}`;
}

const WHY: Record<string, string> = { coarse: "scanned too coarsely", tilted: "tilted", handwriting: "handwriting or faint print" };

/** Pages that look like a table but gave no rows (brief 348): how many, which, why, and what to do. Null when none. */
export function unreadNotice(m: Manual): string | null {
  const pages = m.unread_tables ?? [];
  if (!pages.length) return null;
  const head = pages.length === 1 ? "1 page looks like a table" : `${pages.length} pages look like tables`;
  const each = pages.map((p) => `page ${p.page} (${WHY[p.reason] ?? "rows could not be made out"})`).join(", ");
  return `${head} but gave no rows: ${each}. Scan at 200 dpi or more, or add by hand.`;
}

export const isReading = (m: Manual) => m.scan_state === "reading" && !m.scan_stalled;
