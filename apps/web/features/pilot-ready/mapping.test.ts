import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { SAMPLE_TEMPLATES } from "./mock";
import { applyDraft, errorOrder, importSummary, initialMapping, mappingErrors, parseCsv, parseDraft, previewImport, serializeDraft } from "./mapping";

const mes = SAMPLE_TEMPLATES.find((t) => t.key === "mes_csv")!;
const CSV = 'Start Time,End Time,Equipment,Reason Code,Reason Text,Shift,Planned,Extra\n'
  + '2026-11-02 06:10,2026-11-02 06:25,Filler 1,F12,"Jam, bowl",A,N,hello\n'
  + 'not a date,2026-11-02 07:00,Capper,C1,Cap feed,A,N,\n';

describe("parseCsv", () => {
  it("reads quoted commas, doubled quotes, CRLF and a BOM", () => {
    const f = parseCsv('\uFEFFa,b\r\n"x, y","say ""hi"""\r\n\r\n1,2\r\n');
    assert.deepEqual(f.headers, ["a", "b"]);
    assert.deepEqual(f.rows, [["x, y", 'say "hi"'], ["1", "2"]]);
  });
  it("keeps a last row with no newline and stops at the row cap", () => {
    assert.deepEqual(parseCsv("a\n1\n2").rows, [["1"], ["2"]]);
    const big = parseCsv("a\n" + "1\n".repeat(50), 10);
    assert.equal(big.rows.length, 10);
    assert.equal(big.truncated, true);
  });
});

describe("column mapping", () => {
  const file = parseCsv(CSV);
  it("starts from the template, matching headers by case and spacing, and skips what it does not know", () => {
    const m = initialMapping(mes, file.headers.map((h) => h.toUpperCase()));
    assert.equal(m["START TIME"], "start");
    const m2 = initialMapping(mes, file.headers);
    assert.equal(m2["Equipment"], "machine");
    assert.equal(m2["Extra"], "");
  });
  it("is valid for the template's own mapping", () => {
    assert.deepEqual(mappingErrors("stops", file.headers, initialMapping(mes, file.headers)), {});
  });
  it("names the column when two columns feed one field", () => {
    const m = { ...initialMapping(mes, file.headers), Extra: "machine" };
    const e = mappingErrors("stops", file.headers, m);
    assert.match(e["Equipment"], /also fed by "Extra"/);
    assert.match(e["Extra"], /also fed by "Equipment"/);
  });
  it("lets many columns feed notes", () => {
    const m = { ...initialMapping(mes, file.headers), Extra: "notes", Shift: "notes" };
    assert.deepEqual(mappingErrors("stops", file.headers, m), {});
  });
  it("says which required field has no column", () => {
    const m = { ...initialMapping(mes, file.headers), "Start Time": "" };
    const e = mappingErrors("stops", file.headers, m);
    assert.equal(e["required:start"], "Pick a column for Start time. Nothing can import without it.");
  });
  it("rejects a field the target cannot hold", () => {
    const e = mappingErrors("stops", file.headers, { ...initialMapping(mes, file.headers), Extra: "opened_at" });
    assert.match(e["Extra"], /not something a stop can hold/);
  });
  it("orders errors as the page shows them: columns, then required fields", () => {
    assert.deepEqual(errorOrder("stops", ["a", "b"]), ["a", "b", "required:machine", "required:start"]);
  });
});

describe("preview as it will import", () => {
  const file = parseCsv(CSV);
  const m = { ...initialMapping(mes, file.headers), Extra: "notes" };
  it("maps each cell to its field and joins notes with the column name", () => {
    const rows = previewImport("stops", file, m);
    assert.equal(rows[0].cells.machine, "Filler 1");
    assert.equal(rows[0].cells.reason, "Jam, bowl");
    assert.equal(rows[0].cells.notes, "Extra: hello");
    assert.deepEqual(rows[0].problems, []);
  });
  it("flags a bad date on its row instead of hiding it", () => {
    const rows = previewImport("stops", file, m);
    assert.deepEqual(rows[1].problems, ['Start time "not a date" is not a date']);
  });
  it("shows at most ten rows", () => {
    const f = parseCsv("Equipment,Start Time\n" + "M1,2026-11-02 06:00\n".repeat(30));
    assert.equal(previewImport("stops", f, initialMapping(mes, f.headers)).length, 10);
  });
  it("says what is missing when a required cell is empty", () => {
    const f = parseCsv("Equipment,Start Time\n,2026-11-02 06:00\n");
    assert.deepEqual(previewImport("stops", f, initialMapping(mes, f.headers))[0].problems, ["Machine is empty"]);
  });
  it("summarises in words", () => {
    assert.match(importSummary(2, false, 0), /^2 rows in the file\. The first 2 look right\.$/);
    assert.match(importSummary(5000, true, 1), /5000\+ rows.*1 of the first 10 has a problem/);
  });
});

describe("mapping draft", () => {
  it("round-trips and only touches columns this file has", () => {
    const base = { A: "machine", B: "" };
    const raw = serializeDraft("mes_csv", { A: "", B: "notes", Gone: "start" });
    assert.deepEqual(applyDraft(base, parseDraft(raw)!), { A: "", B: "notes" });
  });
  it("ignores a broken draft", () => { assert.equal(parseDraft("{nope"), null); assert.equal(parseDraft("[]"), null); });
});
