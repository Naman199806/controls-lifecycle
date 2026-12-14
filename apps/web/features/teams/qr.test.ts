import assert from "node:assert/strict";
import { test } from "node:test";
import { qrMatrix, qrSvg } from "./qr";

test("size grows with the text and finder patterns sit in three corners", () => {
  const small = qrMatrix("hi");
  assert.equal(small.length, 21);
  const m = qrMatrix("https://racklore.example/tickets/scan/mach-filler");
  const n = m.length;
  assert.ok(n > 21 && (n - 17) % 4 === 0);
  for (const [ox, oy] of [[0, 0], [n - 7, 0], [0, n - 7]]) {
    assert.ok(m[oy][ox] && m[oy + 6][ox + 6] && m[oy + 3][ox + 3], "finder ring and centre are dark");
    assert.ok(!m[oy + 1][ox + 1] && !m[oy + 5][ox + 5], "the ring inside is light");
  }
  assert.equal(m[n - 8][8], true, "the fixed dark module");
});

test("timing patterns alternate along row 6 and column 6", () => {
  const m = qrMatrix("https://racklore.example/tickets/scan/mach-filler");
  for (let i = 8; i < m.length - 8; i++) { assert.equal(m[6][i], i % 2 === 0); assert.equal(m[i][6], i % 2 === 0); }
});

test("too long a text is refused; the SVG is labelled", () => {
  assert.throws(() => qrMatrix("x".repeat(300)), /too long/);
  const svg = qrSvg("hello", "QR code for Capper");
  assert.match(svg, /role="img" aria-label="QR code for Capper"/);
});
