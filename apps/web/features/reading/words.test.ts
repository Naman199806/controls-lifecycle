import { test } from "node:test";
import assert from "node:assert/strict";
import { dateWords, numberWords } from "./words";

test("numbers and dates are said in words", () => {
  assert.equal(numberWords("1250", "en"), "one thousand two hundred fifty");
  assert.equal(numberWords("1.25", "en"), "one point two five");
  assert.equal(numberWords("-21000", "en"), "minus twenty-one thousand");
  assert.equal(numberWords("1250", "es"), "mil doscientos cincuenta");
  assert.equal(numberWords("1.25", "es"), "uno coma dos cinco");
  assert.equal(numberWords("21100", "es"), "veintiún mil cien");
  assert.equal(numberWords("2000031", "es"), "dos millones treinta y uno");
  assert.equal(numberWords("1e21", "en"), "1e21");
  assert.equal(dateWords("2026-05-06", "en"), "May 6, 2026");
  assert.equal(dateWords("2026-05-06", "es"), "6 de mayo de 2026");
});
