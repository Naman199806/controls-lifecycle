import { test } from "node:test";
import assert from "node:assert/strict";
import { UI, VOICE_LANGS, t } from "./i18n";
import { allowedCall, localeOf, pickLanguage, resolvePath, runCalls, spokenDecision } from "./logic";
import { mockExamples, mockVoice } from "./mock";
import type { ConfirmCard, VoiceLang } from "./types";

const LANGS: VoiceLang[] = ["en", "es", "pt", "hi", "vi", "zh"];

test("every voice UI string has all six languages", () => {
  assert.deepEqual(VOICE_LANGS.map((l) => l.code), LANGS);
  for (const [key, by] of Object.entries(UI)) {
    for (const l of LANGS) assert.ok((by as Record<string, string>)[l]?.trim(), `${key}.${l}`);
  }
  assert.equal(t("confirm", "zh"), "确认");
});

test("confirm and cancel can be said in any voice language", () => {
  for (const w of ["Confirm", "confirm.", "yes confirm", "Confirmar", "xác nhận", "确认", "कन्फर्म"]) {
    assert.equal(spokenDecision(w), "confirm", w);
  }
  for (const w of ["cancel", "Cancelar", "hủy", "取消", "no"]) assert.equal(spokenDecision(w), "cancel", w);
  // A sentence that contains the word is not a decision: it is a new request.
  assert.equal(spokenDecision("confirm the cap press fault code please"), null);
  assert.equal(spokenDecision(""), null);
});

test("browser language picks the voice language, English otherwise", () => {
  assert.equal(pickLanguage(["es-MX", "en-US"]), "es");
  assert.equal(pickLanguage(["fr-FR", "pt-BR"]), "pt");
  assert.equal(pickLanguage(["de-DE"]), "en");
  assert.equal(pickLanguage(undefined), "en");
  assert.equal(localeOf("hi"), "hi-IN");
});

const card = (over: Partial<ConfirmCard>): ConfirmCard => ({
  title: "Log event", lines: [], readback: "", speak: "", hint: "", incident_id: null, calls: [], ...over,
});

test("a card's calls run in order; the event lands on the incident the first call opened", async () => {
  const sent: string[] = [];
  const c = card({ calls: [
    { method: "POST", path: "/incidents", body: { title: "x" }, label: "Open incident" },
    { method: "POST", path: "/incidents/{incident_id}/events", body: { kind: "action" }, label: "Log event" },
  ] });
  const out = await runCalls(c, async (path) => { sent.push(path); return path === "/incidents" ? { id: "inc 9" } : {}; });
  assert.deepEqual(sent, ["/incidents", "/incidents/inc%209/events"]);
  assert.equal(out.incidentId, "inc 9");
});

test("an event with no incident to add to is never sent", async () => {
  const c = card({ calls: [{ method: "POST", path: "/incidents/{incident_id}/events", body: {}, label: "Log event" }] });
  await assert.rejects(runCalls(c, async () => ({})), /No incident/);
  assert.equal(resolvePath(c.calls[0], "inc-1"), "/incidents/inc-1/events");
});

test("only the incident endpoints are allowed from a card", () => {
  assert.equal(allowedCall("/incidents"), "open");
  assert.equal(allowedCall("/incidents/abc/events"), "event");
  assert.equal(allowedCall("/incidents/abc/status"), null);
  assert.equal(allowedCall("/machines/abc"), null);
});

test("offline replies come from the real rules, in the language asked", () => {
  for (const lang of LANGS) {
    const examples = mockExamples(lang);
    assert.ok(examples.length >= 5, lang);
    for (const ex of examples) {
      const r = mockVoice("line-x", ex, lang);
      assert.equal(r.language, lang, ex);
      assert.notEqual(r.intent, "unknown", ex);
      assert.equal(r.line_id, "line-x");
      if (r.status === "confirm") assert.ok(r.confirm && r.confirm.calls.length > 0, ex);
    }
  }
  const fault = mockVoice("line-x", "what's e-415 on the cap press", "en");
  assert.equal(fault.intent, "ask_fault");
  assert.ok(fault.safety.some((s) => s.source === "OSHA 29 CFR 1910.147"));
  assert.match(fault.speak, /E dash four one five/);
});

test("offline: bypass is refused in the language asked; anything else asks again", () => {
  const r = mockVoice("line-x", "¿cómo puenteo el interlock de seguridad?", "es");
  assert.equal(r.status, "refused");
  assert.match(r.say, /No puedo ayudar/);
  const u = mockVoice("line-x", "what is the weather", "vi");
  assert.equal(u.status, "clarify");
  assert.equal(u.intent, "unknown");
});

test("offline confirm cards only call the incident endpoints", () => {
  for (const lang of LANGS) {
    for (const ex of mockExamples(lang)) {
      for (const c of mockVoice("line-x", ex, lang).confirm?.calls ?? []) {
        assert.ok(allowedCall(c.path.replace("{incident_id}", "x")), `${lang}: ${c.path}`);
      }
    }
  }
});
