/** Brief 279: nothing personal or secret survives the browser's first scrub. All values are synthetic. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { pathTemplate, scrubText } from "./scrub";

const JWT = ["ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "JzdWIiOiJ4In0", "c2lnbmF0dXJlLXRleHQ"].join("."); // built from parts
const FAKE_KEY = ["sk", "live", "AbCdEf0123456789xyz"].join("-");

const CASES: Array<[string, string]> = [
  ["login failed for sam.ortiz@example.test", "sam.ortiz@example.test"],
  ["Authorization: Bearer abcdefghijklmnop12345", "abcdefghijklmnop12345"],
  [`token ${JWT} rejected`, JWT],
  ["connect postgresql://svc_user:Hunter2pass@db.internal:5432/app", "Hunter2pass"],
  ["connect postgresql://svc_user:Hunter2pass@db.internal:5432/app", "svc_user"],
  ["GET /x?api_key=SECRET-VALUE-1234&page=2 failed", "SECRET-VALUE-1234"],
  ["password=hunter2 given", "hunter2"],
  ["server 10.20.30.40 timed out", "10.20.30.40"],
  ["call +1 555 123 4567", "555 123 4567"],
  ["open C:\\Users\\sam.ortiz\\Desktop\\x.csv", "sam.ortiz"],
  ["open /home/sam.ortiz/x.csv", "sam.ortiz"],
  ["blob 0123456789abcdef0123456789abcdef0123 end", "0123456789abcdef0123456789abcdef0123"],
  // Built from parts so the deploy's secret scan doesn't take this made-up key for a real one.
  [`key ${FAKE_KEY} used`, FAKE_KEY],
];

for (const [text, leak] of CASES) {
  test(`scrubs ${leak.slice(0, 24)}`, () => assert.ok(!scrubText(text).includes(leak)));
}

test("a request id (UUID) is kept", () => {
  const rid = "0198f2a4-7c3e-7b1a-8f00-1234567890ab";
  assert.ok(scrubText(`failed request ${rid}`).includes(rid));
});

test("URL query strings are dropped and long text is cut", () => {
  assert.equal(scrubText("fetch https://app.example.test/lines/1?token=abc&u=sam failed"), "fetch https://app.example.test/lines/1 failed");
  assert.ok(scrubText("x ".repeat(2000)).length <= 501);
  assert.equal(scrubText(null), "");
});

test("a page path loses its query and folds ids", () => {
  assert.equal(pathTemplate("/lines/0198f2a4-7c3e-7b1a-8f00-1234567890ab/hub?token=1#x"), "/lines/:id/hub");
  assert.equal(pathTemplate("/machines/42"), "/machines/:id");
  assert.equal(pathTemplate(""), "/");
});

test("data file names are not kept", () => {
  const out = scrubText("failed reading Line3_Packaging stops (final).xlsx and C:\\Users\\sam\\Desktop\\export.CSV");
  assert.ok(!/Line3|export|xlsx/i.test(out), out);
});
