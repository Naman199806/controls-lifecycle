import { test } from "node:test";
import assert from "node:assert/strict";
import {
  embedPath, labelTarget, originOf, parentOrigin, parseOrigins, rackloreLink, severityLabel, shelfText, sinceLabel,
  tokenFrom,
} from "./logic";
import { mockLine, mockMachine } from "./mock";

const TOKEN = "emb_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789-_ab";

test("the embed token comes from ?t= and must look like one", () => {
  assert.equal(tokenFrom(`?t=${TOKEN}`), TOKEN);
  assert.equal(tokenFrom("?t=hmi_abcdefghijkl"), null);
  assert.equal(tokenFrom("?t=emb_<script>"), null);
  assert.equal(tokenFrom(""), null);
  assert.equal(tokenFrom(null), null);
});

test("parent origin: none when not framed, the ancestor when framed", () => {
  const top = {};
  assert.equal(parentOrigin({ self: top, top }), null);
  assert.equal(parentOrigin({ self: {}, top, location: { ancestorOrigins: ["https://acme.maintainx.com"] } }), "https://acme.maintainx.com");
  assert.equal(parentOrigin({ self: {}, top, document: { referrer: "https://teams.microsoft.com/v2/x?y=1" } }), "https://teams.microsoft.com");
  assert.equal(parentOrigin({ self: {}, top, document: { referrer: "" } }), "unknown");
});

test("origins", () => {
  assert.equal(originOf("https://a.example.com/x?y"), "https://a.example.com");
  assert.equal(originOf("javascript:alert(1)"), null);
  assert.equal(originOf("not a url"), null);
  const r = parseOrigins("https://acme.maintainx.com\nhttps://acme.maintainx.com/, https://teams.microsoft.com\nhttp://cmms.example.com https://*.x.com https://a.com/path http://localhost:3000");
  assert.deepEqual(r.origins, ["https://acme.maintainx.com", "https://teams.microsoft.com", "http://localhost:3000"]);
  assert.deepEqual(r.bad, ["http://cmms.example.com", "https://*.x.com", "https://a.com/path"]);
});

test("copy link points at the machine (and fault) in the full app", () => {
  assert.equal(rackloreLink("https://app.racklore.test/", "m 1"), "https://app.racklore.test/machines/m%201");
  assert.equal(rackloreLink("https://app.racklore.test", "m1", "SRVO-062"), "https://app.racklore.test/machines/m1?fault=SRVO-062");
});

test("one label, both: phone -> floor card, CMMS tablet -> embed", () => {
  assert.equal(labelTarget("abc123", null), "/floor?t=abc123");
  assert.equal(labelTarget("abc123", TOKEN), "/embed/scan/abc123");
  assert.equal(labelTarget("abc123", "garbage"), "/floor?t=abc123");
  assert.equal(embedPath("machine", "m1", TOKEN), `/embed/machine/m1?t=${TOKEN}`);
});

test("labels carry the meaning in words", () => {
  assert.equal(shelfText(0, ["Main · bin 3"]), "None on the shelf");
  assert.equal(shelfText(2, ["Main · bin 3"]), "2 on the shelf · Main · bin 3");
  assert.equal(severityLabel(1), "Critical");
  assert.equal(severityLabel(9), "Fault");
  const now = new Date("2026-12-08T12:00:00Z");
  assert.match(sinceLabel("2026-12-03T06:00:00Z", now), /since 3 Dec/);
  assert.equal(sinceLabel("nope", now), "");
});

test("mock panels are view only and cite the manual page", () => {
  const m = mockMachine("m4");
  assert.equal(m.view_only, true);
  assert.ok(m.open_faults[0].page && m.open_faults[0].manual);
  assert.ok(m.open_faults[0].rung?.citation);
  assert.equal(mockLine("l4").machines[0].open_faults > 0, true);
});
