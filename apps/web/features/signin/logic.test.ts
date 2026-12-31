import assert from "node:assert/strict";
import { test } from "node:test";
import { ApiError } from "../../lib/api/client";
import { JOB_HINT, JOB_LABEL, JOBS } from "../personas/jobs";
import { PERSONA_HINT, PERSONA_LABEL, PERSONAS } from "../personas/logic";
import { STEP_LABELS } from "../ingest/onboarding-state";
import { ACCEPTED_FORMATS } from "../ingest/logic";
import { DATA_SOURCES, NEXT_STEPS, researchSummary } from "../onboarding/logic";
import { signinCatalogs } from "../../lib/i18n/signin-catalog";
import { setupCatalogs, setupTranslator } from "../../lib/i18n/setup-catalog";
import { uploadCatalogs } from "../../lib/i18n/upload-catalog";
import { addSpanish } from "../../lib/i18n/es-words";
import { spanish } from "../../lib/i18n/words-es";
import { errorKey, inviteIsDead, sendErrorKey } from "./logic";

const all = [signinCatalogs, setupCatalogs, uploadCatalogs];
const placeholders = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
// The same word in both languages, or a program's own menu path.
const SAME = new Set(["login.or", "setup.how_studio"]);

test("every word of the first pages is in both languages, with the same placeholders", () => {
  for (const { en } of all) {
    for (const [k, v] of Object.entries(en)) {
      assert.ok(spanish[k]?.trim(), `${k} has no Spanish`);
      if (!SAME.has(k)) assert.notEqual(spanish[k], v, `${k} was not translated`);
      assert.deepEqual(placeholders(spanish[k]), placeholders(v), `${k} placeholders differ`);
    }
  }
});

test("the English words are the ones the rest of the app already uses", () => {
  const s = signinCatalogs.en, o = setupCatalogs.en, u = uploadCatalogs.en;
  for (const j of JOBS) { assert.equal(s[`invite.job_${j}`], JOB_LABEL[j]); assert.equal(s[`invite.hint_${j}`], JOB_HINT[j]); }
  for (const p of PERSONAS) { assert.equal(s[`invite.persona_${p}`], PERSONA_LABEL[p]); assert.equal(s[`invite.persona_hint_${p}`], PERSONA_HINT[p]); }
  for (const [n, label] of Object.entries(STEP_LABELS)) assert.equal(o[`setup.label_${n}`], label);
  for (const d of DATA_SOURCES) {
    assert.equal(o[`setup.src_${d.id}_title`], d.title);
    assert.equal(o[`setup.src_${d.id}_body`], d.body);
    assert.equal(o[`setup.src_${d.id}_file`], d.file);
  }
  for (const n of NEXT_STEPS) {
    assert.equal(o[`setup.next_${n.id}_title`], n.title);
    assert.equal(o[`setup.next_${n.id}_body`], n.body);
    assert.equal(o[`setup.next_${n.id}_action`], n.action);
  }
  for (const f of ACCEPTED_FORMATS) assert.equal(u[`upload.fmt_${f.ext.slice(1)}`], f.line);
});

test("the research summary speaks the page's language", () => {
  const es = setupTranslator("es");
  // Spanish arrives as one file: loaded here the way the browser does it.
  addSpanish(spanish);
  assert.equal(researchSummary({ requested: 1, failed: 0 }, es), "Investigación pedida para 1 máquina. Los estados se actualizan conforme se revisan las fuentes.");
});

test("the sentence on sign-in is two short sentences, names the read-only rule and no number", () => {
  const pitch = signinCatalogs.en["login.pitch"];
  assert.equal(pitch.split(/\.\s|\.$/).filter(Boolean).length, 2);
  assert.match(pitch, /never writes to a PLC, MES or CMMS/);
  assert.doesNotMatch(pitch, /\d/);
});

test("errors get our own words by kind", () => {
  const e = (code: string, status: number) => new ApiError(code, "raw server text", status, null);
  assert.equal(errorKey(e("CLIENT_NETWORK", 0)), "err.network");
  assert.equal(errorKey(e("CLIENT_TIMEOUT", 0)), "err.timeout");
  assert.equal(errorKey(e("SESSION_EXPIRED", 401)), "err.session");
  assert.equal(errorKey(e("FORBIDDEN", 403)), "err.denied");
  assert.equal(errorKey(e("NOT_FOUND", 404)), "err.missing");
  assert.equal(errorKey(e("INTERNAL", 500)), "err.server");
  assert.equal(errorKey(new Error("x")), "err.other");
  assert.equal(sendErrorKey({ status: 429 }), "login.err_rate");
  assert.equal(sendErrorKey({ status: 400, code: "validation_failed" }), "login.err_address");
  assert.equal(sendErrorKey({ status: 500 }), "login.err_send");
  assert.equal(inviteIsDead(e("NOT_FOUND", 404)), true);
  assert.equal(inviteIsDead(e("INTERNAL", 500)), false);
});
