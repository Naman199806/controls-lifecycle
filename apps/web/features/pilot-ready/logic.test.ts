import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { daysLabel, fixHref, groupTemplates, missingHeaders, proofText, summaryLine } from "./logic";
import { SAMPLE_PROOF, SAMPLE_TEMPLATES, sampleDashboard } from "./mock";

describe("pilot ready wording", () => {
  it("says how many days of data", () => {
    assert.equal(daysLabel(null), "No data yet");
    assert.equal(daysLabel(0), "Data since today");
    assert.equal(daysLabel(1), "1 day of data");
    assert.equal(daysLabel(30), "30 days of data");
  });
  it("counts the lines that are ready", () => {
    const d = sampleDashboard();
    assert.equal(summaryLine(d.lines), "1 of 3 lines pilot ready.");
    assert.equal(summaryLine([]), "No lines yet.");
  });
  it("sends each failing line to the page that fixes it", () => {
    const item = (fix_to: string) => ({ key: "k", title: "t", passed: false, number: "", rule: "", fix: "f", fix_to });
    assert.equal(fixHref(item("data-quality"), "l 1"), "/lines/l%201/data-quality");
    assert.equal(fixHref(item("org"), "l1"), "/org");
    assert.equal(fixHref(item("baseline"), "l1"), "/go-live/pilot-ready");
  });
});

describe("starter templates", () => {
  it("has the five CMMS exports and three MES shapes", () => {
    const g = groupTemplates(SAMPLE_TEMPLATES);
    assert.deepEqual(g.cmms.map((t) => t.key), ["maintainx", "fiix", "upkeep", "limble", "sap_pm"]);
    assert.deepEqual(g.mes.map((t) => t.key), ["mes_csv", "mes_excel", "sql_view"]);
  });
  it("lists the headers a file lacks, ignoring case", () => {
    const fiix = SAMPLE_TEMPLATES.find((t) => t.key === "fiix")!;
    assert.deepEqual(missingHeaders(fiix, fiix.headers.map((h) => h.toUpperCase())), []);
    assert.deepEqual(missingHeaders(fiix, fiix.headers.filter((h) => h !== "Asset")), ["Asset"]);
  });
});

describe("read-only proof text", () => {
  it("names every connection and says read only", () => {
    const t = proofText(SAMPLE_PROOF);
    assert.ok(t.includes("Direction: read (read only)"));
    assert.ok(t.includes("ns=2;s=Filler.Run  as run state of Filler 1"));
    assert.ok(proofText({ ...SAMPLE_PROOF, connections: [] }).includes("No connection is set up yet."));
  });
});
