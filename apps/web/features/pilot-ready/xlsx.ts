/** Read the first sheet of an .xlsx in the browser (brief 277), so plants can import the Excel list they already have.
 *  An .xlsx is a zip of small XML files. Only what a plain list needs is read: shared strings, inline strings and numbers.
 *  Formulas are read as their stored value, never calculated. Nothing is executed and nothing leaves the browser. */
import type { ParsedFile } from "./mapping";

export const MAX_XLSX_BYTES = 10 * 1024 * 1024;
const MAX_ENTRY_BYTES = 40 * 1024 * 1024;   // an entry may not expand beyond this (zip bombs)

interface Entry { name: string; method: number; csize: number; usize: number; offset: number }

function entries(b: Uint8Array): Entry[] {
  const v = new DataView(b.buffer, b.byteOffset, b.byteLength);
  let eocd = -1;
  for (let i = b.length - 22; i >= Math.max(0, b.length - 22 - 65535); i--) if (v.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
  if (eocd < 0) throw new Error("This is not an Excel (.xlsx) file.");
  const count = v.getUint16(eocd + 10, true);
  let p = v.getUint32(eocd + 16, true);
  const out: Entry[] = [];
  for (let n = 0; n < count; n++) {
    if (p + 46 > b.length || v.getUint32(p, true) !== 0x02014b50) throw new Error("This Excel file is damaged.");
    const nameLen = v.getUint16(p + 28, true), extraLen = v.getUint16(p + 30, true), commentLen = v.getUint16(p + 32, true);
    out.push({
      name: new TextDecoder().decode(b.subarray(p + 46, p + 46 + nameLen)), method: v.getUint16(p + 10, true),
      csize: v.getUint32(p + 20, true), usize: v.getUint32(p + 24, true), offset: v.getUint32(p + 42, true),
    });
    p += 46 + nameLen + extraLen + commentLen;
  }
  return out;
}

async function read(b: Uint8Array, e: Entry): Promise<string> {
  if (e.usize > MAX_ENTRY_BYTES) throw new Error("This Excel file is too large to read here. Save the sheet as CSV.");
  const v = new DataView(b.buffer, b.byteOffset, b.byteLength);
  const start = e.offset + 30 + v.getUint16(e.offset + 26, true) + v.getUint16(e.offset + 28, true);
  const raw = b.subarray(start, start + e.csize);
  if (e.method === 0) return new TextDecoder().decode(raw);
  if (e.method !== 8) throw new Error("This Excel file uses a compression that cannot be read. Save the sheet as CSV.");
  const stream = new Blob([raw as BlobPart]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
  return new TextDecoder().decode(await new Response(stream).arrayBuffer());
}

const unesc = (s: string) => s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&apos;/g, "'")
  .replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(Number(d))).replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16))).replace(/&amp;/g, "&");
const textOf = (xml: string) => unesc([...xml.matchAll(/<t(?:\s[^>]*)?>([\s\S]*?)<\/t>/g)].map((m) => m[1]).join(""));
/** "C5" -> column index 2. */
const colIndex = (ref: string) => [...ref.replace(/[0-9]/g, "")].reduce((n, ch) => n * 26 + ch.charCodeAt(0) - 64, 0) - 1;

export function parseSheet(sheetXml: string, shared: string[], maxRows = 5000): ParsedFile {
  const rows: string[][] = [];
  let truncated = false;
  for (const rm of sheetXml.matchAll(/<row\b[^>]*?(?:\/>|>([\s\S]*?)<\/row>)/g)) {
    const cells: string[] = [];
    let at = 0;
    for (const cm of (rm[1] ?? "").matchAll(/<c\b([^>]*?)(?:\/>|>([\s\S]*?)<\/c>)/g)) {
      const attrs = cm[1], body = cm[2] ?? "";
      const ref = /\br="([A-Z]+)\d+"/.exec(attrs);
      const i = ref ? colIndex(ref[1]) : at;
      const type = /\bt="(\w+)"/.exec(attrs)?.[1];
      const val = /<v>([\s\S]*?)<\/v>/.exec(body)?.[1] ?? "";
      let text = type === "s" ? shared[Number(val)] ?? "" : type === "inlineStr" ? textOf(body) : unesc(val);
      if (type === "b") text = val === "1" ? "TRUE" : "FALSE";
      while (cells.length < i) cells.push("");
      cells[i] = text.trim();
      at = i + 1;
    }
    if (cells.some((c) => c !== "")) rows.push(cells);
    if (rows.length > maxRows + 1) { truncated = true; break; }
  }
  const [head = [], ...body] = rows;
  const width = head.length;
  return { headers: head, rows: body.slice(0, maxRows).map((r) => Array.from({ length: width }, (_, i) => r[i] ?? "")), truncated };
}

/** The first worksheet of the workbook, as headers plus rows. Dates stay as the number Excel stores; export dates as text. */
export async function parseXlsx(buf: ArrayBuffer, maxRows = 5000): Promise<ParsedFile> {
  if (buf.byteLength > MAX_XLSX_BYTES) throw new Error("This Excel file is over 10 MB. Save the sheet as CSV.");
  const b = new Uint8Array(buf);
  const all = entries(b);
  const by = (n: string) => all.find((e) => e.name === n);
  const sheets = all.filter((e) => /^xl\/worksheets\/sheet\d+\.xml$/.test(e.name)).sort((x, y) => x.name.localeCompare(y.name, "en", { numeric: true }));
  if (!sheets.length) throw new Error("This Excel file has no sheet to read.");
  const ss = by("xl/sharedStrings.xml");
  const shared = ss ? [...(await read(b, ss)).matchAll(/<si\b[^>]*>([\s\S]*?)<\/si>/g)].map((m) => textOf(m[1])) : [];
  return parseSheet(await read(b, sheets[0]), shared, maxRows);
}
