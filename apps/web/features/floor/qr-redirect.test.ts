import { test } from "node:test";
import assert from "node:assert/strict";
import { QR_PATH_RE, qrRedirects } from "./qr-redirect";

const CODE = "Abcdefghijklmnopqrstuv_-12";

test("a machine QR code /q/{code} goes to the same place as /floor/t/{token}", () => {
  const rules = qrRedirects();
  const good = rules.find((r) => r.destination === "/floor/t/:code");
  assert.ok(good);
  assert.equal(good.source, `/q/:code(${QR_PATH_RE})`);
  assert.equal(good.permanent, false);          // tokens can be revoked: never cache the redirect
});

test("a code that cannot be a label token goes to the floor app, never into a path", () => {
  const rules = qrRedirects();
  assert.equal(rules[rules.length - 1].destination, "/floor");
  assert.equal(rules[rules.length - 1].source, "/q/:rest*");
  const re = new RegExp(`^(?:${QR_PATH_RE})$`);
  assert.ok(re.test(CODE));
  for (const bad of ["", "short", "../../etc/passwd", "a".repeat(65), `${CODE}?x=1`, "https://evil.example/x"]) {
    assert.equal(re.test(bad), false, bad);
  }
});

test("the pattern is the floor label token pattern", async () => {
  const { TOKEN_RE } = await import("./logic");
  assert.equal(`^(?:${QR_PATH_RE})$`, TOKEN_RE.source.replace(/^\^/, "^(?:").replace(/\$$/, ")$"));
});
