/** "Try it on your stop log" (brief 189): everything here runs in the browser on the person's own file. Pure functions,
 *  no fetches, no storage: unit-tested in stop-log.test.ts. Read only; nothing is sent anywhere. */

export type DateOrder = "month_first" | "day_first";
export type FieldKey = "machine" | "start" | "end" | "duration" | "reason" | "code";
export type Mapping = Partial<Record<FieldKey, number>>;

export const MAX_BYTES = 20 * 1024 * 1024;
export const MAX_ROWS = 200_000;

export const FIELDS: { key: FieldKey; label: string; need: string }[] = [
  { key: "start", label: "Stop start", need: "required" },
  { key: "end", label: "Stop end", need: "this or duration" },
  { key: "duration", label: "Duration", need: "this or stop end" },
  { key: "machine", label: "Machine", need: "optional" },
  { key: "reason", label: "Reason", need: "optional" },
  { key: "code", label: "Fault code", need: "optional" },
];

// ---------- reading the file ----------

/** CSV / TSV / semicolon text to rows of cells. Quotes, doubled quotes and line breaks inside quotes are honoured. */
export function parseDelimited(text: string): string[][] {
  const src = text.replace(/^﻿/, "");
  const first = src.split(/\r?\n/, 1)[0] ?? "";
  const count = (c: string) => first.split(c).length - 1;
  const delim = [",", "\t", ";"].reduce((best, c) => (count(c) > count(best) ? c : best), ",");
  const rows: string[][] = [];
  let row: string[] = [], cell = "", quoted = false;
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (quoted) {
      if (ch === '"') { if (src[i + 1] === '"') { cell += '"'; i++; } else quoted = false; } else cell += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === delim) { row.push(cell); cell = ""; }
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && src[i + 1] === "\n") i++;
      row.push(cell); cell = ""; rows.push(row); row = [];
    } else cell += ch;
  }
  if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
  return rows;
}

export const readTable = parseDelimited;

const u16 = (d: DataView, o: number) => d.getUint16(o, true);
const u32 = (d: DataView, o: number) => d.getUint32(o, true);

async function inflateRaw(bytes: Uint8Array): Promise<Uint8Array> {
  const stream = new Blob([bytes as BlobPart]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

/** Minimal .xlsx reader (a zip of XML): the first worksheet, as text cells. Dates stay serial numbers (see parseTime). */
export async function readXlsx(buf: ArrayBuffer): Promise<string[][]> {
  const bytes = new Uint8Array(buf);
  const d = new DataView(buf);
  let eocd = -1;
  for (let i = bytes.length - 22; i >= Math.max(0, bytes.length - 65_557); i--) if (u32(d, i) === 0x06054b50) { eocd = i; break; }
  if (eocd < 0) throw new Error("This does not look like an Excel .xlsx file.");
  const entries = new Map<string, { method: number; size: number; offset: number }>();
  let p = u32(d, eocd + 16);
  for (let n = u16(d, eocd + 10); n > 0 && u32(d, p) === 0x02014b50; n--) {
    const nameLen = u16(d, p + 28), extra = u16(d, p + 30), comment = u16(d, p + 32);
    entries.set(new TextDecoder().decode(bytes.subarray(p + 46, p + 46 + nameLen)),
      { method: u16(d, p + 10), size: u32(d, p + 20), offset: u32(d, p + 42) });
    p += 46 + nameLen + extra + comment;
  }
  const text = async (name: string): Promise<string | null> => {
    const e = entries.get(name);
    if (!e) return null;
    const start = e.offset + 30 + u16(d, e.offset + 26) + u16(d, e.offset + 28);
    const raw = bytes.subarray(start, start + e.size);
    return new TextDecoder().decode(e.method === 0 ? raw : await inflateRaw(raw));
  };
  const sheetName = [...entries.keys()].filter((k) => /^xl\/worksheets\/sheet\d+\.xml$/.test(k)).sort((a, b) => a.localeCompare(b, "en", { numeric: true }))[0];
  if (!sheetName) throw new Error("No worksheet found in this Excel file.");
  const parse = (x: string) => new DOMParser().parseFromString(x, "application/xml");
  const sharedXml = await text("xl/sharedStrings.xml");
  const shared = sharedXml
    ? [...parse(sharedXml).getElementsByTagName("si")].map((si) => [...si.getElementsByTagName("t")].map((t) => t.textContent ?? "").join(""))
    : [];
  const sheet = parse((await text(sheetName)) ?? "");
  const rows: string[][] = [];
  for (const r of [...sheet.getElementsByTagName("row")]) {
    const out: string[] = [];
    for (const c of [...r.getElementsByTagName("c")]) {
      const col = (c.getAttribute("r") ?? "").replace(/\d+/g, "").split("").reduce((n, ch) => n * 26 + ch.charCodeAt(0) - 64, 0) - 1;
      const t = c.getAttribute("t");
      const v = c.getElementsByTagName("v")[0]?.textContent ?? "";
      out[col >= 0 ? col : out.length] = t === "s" ? (shared[Number(v)] ?? "") : t === "inlineStr" ? [...c.getElementsByTagName("t")].map((x) => x.textContent ?? "").join("") : v;
    }
    const rn = Number(r.getAttribute("r")) - 1;
    if (rn >= 0) while (rows.length < rn) rows.push([]);
    rows.push(Array.from(out, (x) => x ?? ""));
  }
  return rows;
}

/** CSV, TSV, text or Excel, decided by the file name. Throws a plain-words Error. */
export async function readFile(file: File): Promise<string[][]> {
  if (file.size > MAX_BYTES) throw new Error("That file is over 20 MB. Save just the stop log columns and try again.");
  const rows = /\.xls[xm]$/i.test(file.name) ? await readXlsx(await file.arrayBuffer())
    : /\.xls$/i.test(file.name) ? (() => { throw new Error("Old .xls files are not supported. Save it as .xlsx or CSV and try again."); })()
    : parseDelimited(await file.text());
  if (rows.length > MAX_ROWS) throw new Error(`That file has more than ${MAX_ROWS.toLocaleString("en-US")} rows. Try a shorter date range.`);
  return rows;
}

// ---------- mapping ----------

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const HEADERS: Record<FieldKey, RegExp> = {
  start: /\b(start|begin|from|opened|down ?from|stop time|time stopped|began)\b/,
  end: /\b(end|stop end|finish|resume|restart|to|until|closed|back up|ended)\b/,
  duration: /\b(duration|minutes|mins?|downtime|down time|lost|seconds|secs?|length|elapsed)\b/,
  machine: /\b(machine|equipment|asset|station|line|cell|unit|area)\b/,
  reason: /\b(reason|cause|description|comment|notes?|problem|issue|text)\b/,
  code: /\b(code|fault|alarm|error|id)\b/,
};

/** Rule-based column placement from header words. Each column goes to at most one field. */
export function autoMap(headers: string[]): Mapping {
  const m: Mapping = {};
  const used = new Set<number>();
  const order: FieldKey[] = ["start", "end", "duration", "machine", "code", "reason"];
  for (const f of order) {
    const i = headers.findIndex((h, idx) => !used.has(idx) && HEADERS[f].test(norm(h)) && !(f === "start" && /\bend\b/.test(norm(h))));
    if (i >= 0) { m[f] = i; used.add(i); }
  }
  if (m.end === m.start) delete m.end;
  return m;
}

/** The header row: the first of the top 12 rows whose cells match at least two kinds of stop-log header. */
export function findHeader(rows: string[][]): number {
  for (let i = 0; i < Math.min(rows.length, 12); i++) {
    const m = autoMap(rows[i]);
    if (m.start !== undefined && (m.end !== undefined || m.duration !== undefined)) return i;
  }
  for (let i = 0; i < Math.min(rows.length, 12); i++) if (rows[i].filter((c) => c.trim()).length >= 3) return i;
  return 0;
}

export function mappingReady(m: Mapping): boolean {
  return m.start !== undefined && (m.end !== undefined || m.duration !== undefined);
}

// ---------- values ----------

/** Milliseconds as if the clock time were UTC (no time zone is guessed; only differences and dates are used). */
export function parseTime(v: string, order: DateOrder): number | null {
  const s = v.trim();
  if (!s) return null;
  if (/^\d{5}(\.\d+)?$/.test(s)) { const n = Number(s); return n > 30000 && n < 80000 ? Math.round((n - 25569) * 86_400_000 / 60_000) * 60_000 : null; }
  const iso = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?/);
  let y: number, mo: number, da: number, rest: string;
  if (iso) { y = +iso[1]; mo = +iso[2]; da = +iso[3]; rest = iso[4] ? `${iso[4]}:${iso[5]}${iso[6] ? ":" + iso[6] : ""}` : ""; }
  else {
    const m = s.match(/^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})(?:[ T,]+(.*))?$/);
    if (!m) return null;
    const a = +m[1], b = +m[2];
    [mo, da] = order === "month_first" ? [a, b] : [b, a];
    y = +m[3] < 100 ? 2000 + +m[3] : +m[3];
    rest = m[4] ?? "";
  }
  let h = 0, mi = 0, se = 0;
  if (rest) {
    const t = rest.trim().match(/^(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?/);
    if (!t) return null;
    h = +t[1]; mi = +t[2]; se = t[3] ? +t[3] : 0;
    if (t[4]) { const pm = /p/i.test(t[4]); if (h === 12) h = pm ? 12 : 0; else if (pm) h += 12; }
  }
  if (mo < 1 || mo > 12 || da < 1 || da > 31 || h > 23 || mi > 59) return null;
  const ms = Date.UTC(y, mo - 1, da, h, mi, se);
  return new Date(ms).getUTCMonth() === mo - 1 ? ms : null;
}

/** Minutes from "30", "00:30:00", "12 min", "1h 5m"; a header that says seconds or hours changes the unit. */
export function parseDuration(v: string, header: string): number | null {
  // "12,5" is twelve and a half; "1,250" is a thousand and more
  const s = v.trim().toLowerCase().replace(/(\d),(\d{1,2})(?!\d)/g, "$1.$2");
  if (!s) return null;
  const hms = s.match(/^(\d+):(\d{2})(?::(\d{2}))?$/);
  if (hms) return +hms[1] * 60 + +hms[2] + (hms[3] ? +hms[3] / 60 : 0);
  const hm = s.match(/^(?:(\d+(?:\.\d+)?)\s*h(?:ours?|rs?)?)?\s*(?:(\d+(?:\.\d+)?)\s*m(?:in(?:ute)?s?)?)?$/);
  if (hm && (hm[1] || hm[2])) return Number(hm[1] ?? 0) * 60 + Number(hm[2] ?? 0);
  const n = Number(s.replace(/,/g, ""));
  if (!Number.isFinite(n)) return null;
  const h = norm(header);
  if (/\b(sec|secs|seconds)\b/.test(h)) return n / 60;
  if (/\b(hr|hrs|hours?)\b/.test(h)) return n * 60;
  return n;
}

// ---------- the result ----------

export interface Skipped { row: number; reason: string }
export interface DayLoss { date: string; minutes: number; stops: number }
export interface RepeatLoss { machine: string; reason: string; count: number; minutes: number }
export interface StopLogResult {
  rowsRead: number; stops: number; totalMinutes: number; mttrMinutes: number;
  perDay: DayLoss[]; baseline: { from: string; to: string; days: number; minutesPerDay: number };
  biggest: RepeatLoss | null; skipped: Skipped[];
}

const r1 = (n: number) => Math.round(n * 10) / 10;
const dayOf = (ms: number) => new Date(ms).toISOString().slice(0, 10);
const MAX_STOP_MINUTES = 24 * 60;

/** Rows after the header, the chosen columns, the date order: the stops that count, and every row that does not, with why.
 *  `row` numbers are the file's own (1 = first line), so a person can find them. Blank lines are not rows. */
export function analyze(rows: string[][], headerRow: number, map: Mapping, order: DateOrder): StopLogResult {
  const headers = rows[headerRow] ?? [];
  const get = (r: string[], f: FieldKey) => (map[f] === undefined ? "" : (r[map[f] as number] ?? "").trim());
  const seen = new Map<string, number>();
  const skipped: Skipped[] = [];
  const stops: { start: number; minutes: number; machine: string; reason: string }[] = [];
  let rowsRead = 0;
  for (let i = headerRow + 1; i < rows.length; i++) {
    const r = rows[i];
    if (r.every((c) => !c.trim())) continue;
    rowsRead++;
    const row = i + 1;
    const start = parseTime(get(r, "start"), order);
    if (start === null) { skipped.push({ row, reason: get(r, "start") ? `start time "${get(r, "start").slice(0, 30)}" is not a date and time` : "no start time" }); continue; }
    let minutes: number | null = null;
    if (map.end !== undefined && get(r, "end")) {
      const end = parseTime(get(r, "end"), order);
      if (end === null) { skipped.push({ row, reason: `end time "${get(r, "end").slice(0, 30)}" is not a date and time` }); continue; }
      if (end < start) { skipped.push({ row, reason: "ends before it starts" }); continue; }
      minutes = (end - start) / 60_000;
    } else if (map.duration !== undefined) {
      minutes = parseDuration(get(r, "duration"), headers[map.duration] ?? "");
    }
    if (minutes === null) { skipped.push({ row, reason: map.end !== undefined ? "no end time or duration" : "no duration" }); continue; }
    if (minutes <= 0) { skipped.push({ row, reason: "zero minutes" }); continue; }
    if (minutes > MAX_STOP_MINUTES) { skipped.push({ row, reason: "longer than 24 hours; probably a missing end time, check it" }); continue; }
    const machine = get(r, "machine") || "(no machine)";
    const reason = get(r, "reason") || get(r, "code") || "(no reason)";
    const key = `${start}|${machine}|${minutes}|${reason}`;
    const prior = seen.get(key);
    if (prior !== undefined) { skipped.push({ row, reason: `the same as row ${prior}` }); continue; }
    seen.set(key, row);
    stops.push({ start, minutes, machine, reason });
  }
  const total = stops.reduce((a, s) => a + s.minutes, 0);
  const byDay = new Map<string, DayLoss>();
  for (const s of stops) {
    const k = dayOf(s.start);
    const d = byDay.get(k) ?? { date: k, minutes: 0, stops: 0 };
    d.minutes += s.minutes; d.stops += 1; byDay.set(k, d);
  }
  const perDay: DayLoss[] = [];
  const keys = [...byDay.keys()].sort();
  if (keys.length) {
    for (let t = Date.parse(keys[0]); t <= Date.parse(keys[keys.length - 1]); t += 86_400_000) {
      const k = dayOf(t);
      const d = byDay.get(k);
      perDay.push({ date: k, minutes: r1(d?.minutes ?? 0), stops: d?.stops ?? 0 });
    }
  }
  const groups = new Map<string, RepeatLoss>();
  for (const s of stops) {
    const k = `${s.machine.toLowerCase()}|${s.reason.toLowerCase()}`;
    const g = groups.get(k) ?? { machine: s.machine, reason: s.reason, count: 0, minutes: 0 };
    g.count += 1; g.minutes += s.minutes; groups.set(k, g);
  }
  const repeats = [...groups.values()].filter((g) => g.count >= 2).sort((a, b) => b.minutes - a.minutes);
  return {
    rowsRead, stops: stops.length, totalMinutes: r1(total), mttrMinutes: stops.length ? r1(total / stops.length) : 0,
    perDay,
    baseline: { from: perDay[0]?.date ?? "", to: perDay[perDay.length - 1]?.date ?? "", days: perDay.length, minutesPerDay: perDay.length ? r1(total / perDay.length) : 0 },
    biggest: repeats[0] ? { ...repeats[0], minutes: r1(repeats[0].minutes) } : null,
    skipped,
  };
}
