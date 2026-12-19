import assert from "node:assert/strict";
import { test } from "node:test";
import { checkRows, departmentKey, lineBatches, personPositions, PLANT_SOURCES, reasonList, sourceMapping, unmatchedDepartments } from "./imports";
import { mappingErrors, parseCsv } from "./mapping";
import { parseXlsx } from "./xlsx";

const source = (key: string) => PLANT_SOURCES.find((s) => s.key === key)!;

test("asset list: template mapping covers the headers, no errors, rows become API rows", () => {
  const f = parseCsv("Station,Machine,Vendor,Catalog Number,Install Year,Criticality,Bottleneck\nFiller,Filler PLC,Rockwell Automation,1756-L83E,2019,a,yes\nCapper,Capper drive,,,,,\n");
  const t = source("plant_assets");
  const m = sourceMapping(t, f.headers);
  assert.deepEqual(mappingErrors(t.target, f.headers, m), {});
  const c = checkRows(t.target, f, m);
  assert.equal(c.rows.length, 2);
  const [[a, b]] = lineBatches(c.rows);
  assert.deepEqual(a, { station: "Filler", machine: "Filler PLC", vendor: "Rockwell Automation", catalog_number: "1756-L83E", install_year: 2019, criticality_class: "A", bottleneck: true });
  assert.equal(b.bottleneck, false);
  assert.equal("vendor" in b, false);
});

test("asset list: bad year, bad class and duplicates are set aside with a reason, not guessed", () => {
  const f = parseCsv("Station,Machine,Install Year,Criticality\nS1,M1,1850,A\nS1,M2,2020,Z\nS1,M3,2020,B\nS1,M3,2021,B\n,M4,2020,A\n");
  const t = source("plant_assets");
  const c = checkRows(t.target, f, sourceMapping(t, f.headers));
  assert.deepEqual(c.rows.map((r) => r.machine), ["M3"]);
  assert.equal(c.rejected.length, 4);
  assert.match(c.rejected[0].problems[0], /between 1900 and 2100/);
  assert.match(c.rejected[1].problems[0], /must be A, B or C/);
  assert.match(c.rejected[2].problems[0], /appears twice/);
  assert.match(c.rejected[3].problems[0], /Station is empty/);
});

test("batches of 500", () => {
  const rows = Array.from({ length: 1201 }, (_, i) => ({ station: "S", machine: `M${i}` }));
  assert.deepEqual(lineBatches(rows).map((b) => b.length), [500, 500, 201]);
});

test("Entra export: mail wins over user principal name, department words map to keys", () => {
  const f = parseCsv("User principal name,Display name,Job title,Department,Mail\nana@example.test,Ana Test,Maintenance lead,Maintenance,ana.test@example.test\nbo@example.test,Bo Test,,Packaging Operations,\n");
  const t = source("entra_users");
  const m = sourceMapping(t, f.headers);
  assert.equal(m["Mail"], "email");
  assert.equal(m["User principal name"], "");
  const c = checkRows(t.target, f, m);
  assert.equal(c.rows.length, 1);                       // Bo has no Mail, so the required email is empty
  assert.match(c.rejected[0].problems[0], /Email is empty/);
  assert.deepEqual(personPositions(c.rows, "p1"), [{ title: "Maintenance lead", name: "Ana Test", email: "ana.test@example.test", department: "maintenance", plant_id: "p1" }]);
});

test("people: bad and repeated emails are set aside; unknown departments are reported", () => {
  const f = parseCsv("Name,Email,Department\nA,a@x.test,Quality\nB,not-an-email,Quality\nC,A@X.TEST,Quality\nD,d@x.test,Catering\n");
  const t = source("people_csv");
  const c = checkRows(t.target, f, sourceMapping(t, f.headers));
  assert.deepEqual(c.rows.map((r) => r.name), ["A", "D"]);
  assert.equal(c.rejected.length, 2);
  assert.deepEqual(unmatchedDepartments(c.rows), ["Catering"]);
  assert.equal(personPositions(c.rows)[1].department, undefined);
  assert.equal(personPositions(c.rows)[1].title, "Team member");
});

test("department wording", () => {
  assert.equal(departmentKey("Controls & Automation"), "controls");
  assert.equal(departmentKey("QA"), "quality");
  assert.equal(departmentKey("Plant Manager"), "plant_leadership");
  assert.equal(departmentKey(""), null);
  assert.equal(departmentKey("Catering"), null);
});

test("stop reasons keep their own code and category, one entry each", () => {
  const f = parseCsv("Reason,Code,Category\nJam  at  infeed,J01,Mechanical\nNo film,M07,Material\nJam at infeed,J01,Mechanical\n");
  const t = source("stop_reason_list");
  const c = checkRows(t.target, f, sourceMapping(t, f.headers));
  assert.deepEqual(reasonList(c.rows), [{ label: "Jam at infeed", code: "J01", category: "Mechanical" }, { label: "No film", code: "M07", category: "Material" }]);
  assert.equal(c.rejected.length, 1);
});

// --- Excel: a stored (uncompressed) zip built here, so the test needs no fixture file and no real customer data ---
function zip(files: Record<string, string>): ArrayBuffer {
  const enc = new TextEncoder(), parts: Uint8Array[] = [], central: Uint8Array[] = [];
  let offset = 0;
  for (const [name, text] of Object.entries(files)) {
    const n = enc.encode(name), d = enc.encode(text);
    const lh = new DataView(new ArrayBuffer(30)); lh.setUint32(0, 0x04034b50, true); lh.setUint32(18, d.length, true); lh.setUint32(22, d.length, true); lh.setUint16(26, n.length, true);
    const ch = new DataView(new ArrayBuffer(46)); ch.setUint32(0, 0x02014b50, true); ch.setUint32(20, d.length, true); ch.setUint32(24, d.length, true); ch.setUint16(28, n.length, true); ch.setUint32(42, offset, true);
    parts.push(new Uint8Array(lh.buffer), n, d); central.push(new Uint8Array(ch.buffer), n);
    offset += 30 + n.length + d.length;
  }
  const cdSize = central.reduce((s, p) => s + p.length, 0);
  const end = new DataView(new ArrayBuffer(22)); end.setUint32(0, 0x06054b50, true); end.setUint16(8, Object.keys(files).length, true); end.setUint16(10, Object.keys(files).length, true); end.setUint32(12, cdSize, true); end.setUint32(16, offset, true);
  const all = [...parts, ...central, new Uint8Array(end.buffer)];
  const out = new Uint8Array(all.reduce((s, p) => s + p.length, 0));
  let o = 0; for (const p of all) { out.set(p, o); o += p.length; }
  return out.buffer;
}

test("xlsx: shared strings, inline strings, numbers, gaps and entities", async () => {
  const sheet = `<worksheet><sheetData>
    <row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="D1" t="inlineStr"><is><t>Install Year</t></is></c></row>
    <row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2" t="s"><v>3</v></c><c r="D2"><v>2019</v></c></row>
    <row r="3"/>
    <row r="4"><c r="A4" t="s"><v>2</v></c><c r="B4" t="s"><v>4</v></c></row></sheetData></worksheet>`;
  const shared = `<sst><si><t>Station</t></si><si><t>Machine</t></si><si><t>Fill</t></si><si><r><t>Mixer </t></r><r><t>A &amp; B</t></r></si><si><t>Capper</t></si></sst>`;
  const f = await parseXlsx(zip({ "xl/worksheets/sheet1.xml": sheet, "xl/sharedStrings.xml": shared }));
  assert.deepEqual(f.headers, ["Station", "Machine", "", "Install Year"]);
  assert.deepEqual(f.rows, [["Fill", "Mixer A & B", "", "2019"], ["Fill", "Capper", "", ""]]);
});

test("xlsx: not a workbook, and a workbook without a sheet, say so", async () => {
  await assert.rejects(parseXlsx(new TextEncoder().encode("a,b\n1,2").buffer as ArrayBuffer), /not an Excel/);
  await assert.rejects(parseXlsx(zip({ "docProps/app.xml": "<x/>" })), /no sheet/);
});
