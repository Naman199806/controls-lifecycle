import { test } from "node:test";
import assert from "node:assert/strict";
import { MOCK_RESULT } from "./mock";
import { noUploadResult } from "./store";

test("with a real API, a company that uploaded nothing shows nothing: never the sample project (brief 325)", () => {
  assert.equal(noUploadResult(true).devices.length, 0);
  assert.equal(noUploadResult(false), MOCK_RESULT);   // the offline build is all sample data
});
