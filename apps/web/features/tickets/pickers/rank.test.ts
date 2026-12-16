import assert from "node:assert/strict";
import { describe, test } from "node:test";
import {
  labelTone, SHOWN, suggestLabels, suggestMembers, suggestParts, suggestPlaces, suggestProjects, suggestStops, suggestTeams, suggestTickets,
  type PartRef, type RankTicket,
} from "./rank";

const t = (id: string, o: Partial<RankTicket> = {}): RankTicket => ({
  id, number: `#${id}`, title: `Ticket ${id}`, status: "todo", machine_id: null, line_id: null, updated_at: "2026-12-01T00:00:00Z",
  labels: [], assignees: [], ...o,
});
const here = { machine_id: "m1", line_id: "l1" };

describe("labels", () => {
  const all = [
    t("1", { line_id: "l1", labels: ["pm"], updated_at: "2026-12-02T00:00:00Z" }),
    t("2", { line_id: "l1", labels: ["jam"], updated_at: "2026-12-05T00:00:00Z" }),
    t("3", { line_id: "l2", labels: ["safety"] }), t("4", { line_id: "l2", labels: ["safety"] }), t("5", { line_id: "l2", labels: ["pm"] }),
  ];

  test("recent on this line first, then most used, with counts; the ticket's own labels are left out", () => {
    const r = suggestLabels(all, here, ["recurring"], "");
    assert.deepEqual(r.items.map((x) => [x.name, x.count]).slice(0, 3), [["jam", 1], ["pm", 2], ["safety", 2]]);
    assert.equal(suggestLabels(all, here, ["jam"], "").items.some((x) => x.name === "jam"), false);
  });

  test("typing filters; Create is offered only for a name that does not exist", () => {
    assert.deepEqual(suggestLabels(all, here, [], "SAF").items.map((x) => x.name), ["safety"]);
    assert.equal(suggestLabels(all, here, [], "SAF").create, "saf");
    assert.equal(suggestLabels(all, here, [], " Safety ").create, null);
    assert.equal(suggestLabels(all, here, ["safety"], "safety").create, null);
    assert.equal(suggestLabels(all, here, [], "").create, null);
  });

  test("a label keeps the same colour", () => {
    assert.equal(labelTone("safety"), labelTone("safety"));
  });
});

describe("tickets to link", () => {
  const all = [
    t("10", { title: "Jam at infeed", updated_at: "2026-12-09T00:00:00Z" }),
    t("11", { line_id: "l1", title: "Label misprint" }),
    t("12", { machine_id: "m1", line_id: "l1", title: "Jam on press" }),
    t("13", { machine_id: "m1", line_id: "l1", status: "done", title: "Old jam" }),
    t("self", { machine_id: "m1" }),
  ];

  test("before typing: open only, this machine, then this line, then recent; never itself or one already linked", () => {
    assert.deepEqual(suggestTickets(all, "self", [], here, "").map((x) => x.id), ["12", "11", "10"]);
    assert.deepEqual(suggestTickets(all, "self", ["12"], here, "").map((x) => x.id), ["11", "10"]);
  });

  test("searches number or title; closed tickets can be found, after open ones", () => {
    assert.deepEqual(suggestTickets(all, "self", [], here, "jam").map((x) => x.id), ["12", "10", "13"]);
    assert.deepEqual(suggestTickets(all, "self", [], here, "#11").map((x) => x.id), ["11"]);
  });

  test("shows 8", () => {
    const many = Array.from({ length: 20 }, (_, i) => t(String(100 + i)));
    assert.equal(suggestTickets(many, "self", [], here, "").length, SHOWN);
    assert.equal(SHOWN, 8);
  });
});

describe("stops", () => {
  const stops = [
    { id: "a", started_at: "2026-12-10T08:00:00Z", fault_code: "F-401", reason: null },
    { id: "b", started_at: "2026-12-14T08:00:00Z", fault_code: null, reason: "Jam at infeed" },
    { id: "c", started_at: "2026-12-01T08:00:00Z", fault_code: "F-401", reason: null },
  ];
  const now = new Date("2026-12-15T00:00:00Z");

  test("last 7 days, newest first, search by code or text, linked ones left out", () => {
    assert.deepEqual(suggestStops(stops, [], "", now).map((s) => s.id), ["b", "a"]);
    assert.deepEqual(suggestStops(stops, [], "f-401", now).map((s) => s.id), ["a"]);
    assert.deepEqual(suggestStops(stops, [], "jam", now).map((s) => s.id), ["b"]);
    assert.deepEqual(suggestStops(stops, ["b"], "", now).map((s) => s.id), ["a"]);
  });
});

describe("parts", () => {
  const p = (catalog: string, o: Partial<PartRef> = {}): PartRef => ({
    catalog_number: catalog, description: "", vendor: "SKF", machine_id: "m1", machine_name: "Press", critical: false, available: 3, min_qty: 1, bin: "A", stock_id: "s", ...o,
  });

  test("this machine's parts first (critical first), then where used on the line, once each", () => {
    const r = suggestParts([p("Z"), p("B", { critical: true })], [p("Z", { machine_id: "m2" }), p("A", { machine_id: "m2" })], "");
    assert.deepEqual(r.map((x) => [x.catalog_number, x.here]), [["B", true], ["Z", true], ["A", false]]);
  });

  test("search by catalog number, description or bin", () => {
    const own = [p("1756-L61", { description: "Controller", bin: "A-01" }), p("BRG")];
    assert.deepEqual(suggestParts(own, [], "control").map((x) => x.catalog_number), ["1756-L61"]);
    assert.deepEqual(suggestParts(own, [], "a-01").map((x) => x.catalog_number), ["1756-L61"]);
    assert.deepEqual(suggestParts(own, [], "brg").map((x) => x.catalog_number), ["BRG"]);
  });

  test("stock is said plainly", () => {
    const [out, low, ok, none] = suggestParts([p("A", { available: 0 }), p("B", { available: 1, min_qty: 2 }), p("C"), p("D", { available: null, stock_id: null })], [], "");
    assert.deepEqual([out.stock, low.stock, ok.stock, none.stock], ["Out of stock", "Low: 1 left", "3 on hand", "No stock record"]);
  });
});

describe("teams and people", () => {
  const teams = [{ id: "a", name: "Controls" }, { id: "b", name: "Maintenance" }, { id: "c", name: "Quality" }];

  test("the routed team is first and says why", () => {
    const r = suggestTeams(teams, { team_id: "c", rule_label: "servo fault" }, "");
    assert.deepEqual(r.map((x) => x.name), ["Quality", "Controls", "Maintenance"]);
    assert.equal(r[0].why, "Quality — rule: servo fault");
    assert.deepEqual(suggestTeams(teams, null, "main").map((x) => x.name), ["Maintenance"]);
  });

  test("team members first with open load, least loaded first; others after; assigned left out", () => {
    const people = [{ id: "1", name: "Ann" }, { id: "2", name: "Bo" }, { id: "3", name: "Cy" }, { id: "4", name: "Di" }];
    const all = [t("1", { assignees: [{ id: "1" }] }), t("2", { assignees: [{ id: "1" }] }), t("3", { assignees: [{ id: "2" }], status: "done" })];
    const r = suggestMembers(people, ["1", "2", "3"], all, ["3"], "");
    assert.deepEqual(r.map((x) => [x.name, x.open, x.inTeam]), [["Bo", 0, true], ["Ann", 2, true], ["Di", 0, false]]);
  });
});

describe("projects and places", () => {
  const pr = (id: string, o: object = {}) => ({ id, title: `P ${id}`, status: "planned", line_id: "l1", plant_wide: false, updated_at: "2026-12-01T00:00:00Z", ...o });

  test("open projects for this line, then plant-wide; other lines and finished ones are left out", () => {
    const r = suggestProjects([
      pr("plant", { line_id: "l2", plant_wide: true }), pr("other", { line_id: "l2" }), pr("done", { status: "done" }),
      pr("dropped", { status: "dropped" }), pr("line"), pr("in", {}),
    ], "l1", ["in"], "");
    assert.deepEqual(r.map((x) => x.id), ["line", "plant"]);
  });

  test("machines: this line first, then recent, then most used; search by name or line", () => {
    const places = [
      { machine_id: "m1", machine: "Press", line_id: "l1", line: "Filler" }, { machine_id: "m2", machine: "Wrapper", line_id: "l2", line: "Pack" },
      { machine_id: "m3", machine: "Robot", line_id: "l2", line: "Pack" }, { machine_id: "m4", machine: "Air", line_id: "l3", line: "Utility" },
    ];
    const all = [t("1", { machine_id: "m3", updated_at: "2026-12-05T00:00:00Z" }), t("2", { machine_id: "m2", updated_at: "2026-12-09T00:00:00Z" })];
    assert.deepEqual(suggestPlaces(places, all, "l1", null, "").map((p) => p.machine_id), ["m1", "m2", "m3", "m4"]);
    assert.deepEqual(suggestPlaces(places, all, "l1", "m1", "").map((p) => p.machine_id), ["m2", "m3", "m4"]);
    assert.deepEqual(suggestPlaces(places, all, null, null, "pack").map((p) => p.machine_id), ["m2", "m3"]);
  });
});
