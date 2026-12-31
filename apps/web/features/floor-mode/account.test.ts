/** Brief 319: the browser copy is only a cache. The account wins at sign-in; a kiosk with nobody signed in keeps its own. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { DISPLAY_KEY, parseDisplay } from "../floor/display";
import { endAccount, LOCALE_KEY, recordChoice, rememberSignInChoice, SIGN_IN_CHOICE_MS, syncAccount, type AccountIo, type AccountSettings, type Choice } from "./account";
import { GLOVE_CHOSEN_KEY } from "./prefs";

function memory(init: Record<string, string> = {}) {
  const m = new Map(Object.entries(init));
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) };
}
const NONE: AccountSettings = { locale: null, glove: null, glare: null, default_locale: "en" };
function server(rows: Record<string, AccountSettings> = {}) {
  const sent: Choice[] = [];
  let down = false;
  return {
    sent, rows,
    offline: (v: boolean) => { down = v; },
    as(who: string): AccountIo {
      return {
        get: async () => { if (down) throw new Error("offline"); return rows[who] ?? NONE; },
        put: async (c) => { if (down) throw new Error("offline"); sent.push(c); rows[who] = { ...(rows[who] ?? NONE), ...c }; },
      };
    },
  };
}
const display = (s: ReturnType<typeof memory>) => parseDisplay(s.getItem(DISPLAY_KEY));

test("the account wins at sign-in over what the browser had", async () => {
  const s = memory({ [LOCALE_KEY]: "en" });
  await syncAccount(s, "ana", server({ ana: { ...NONE, locale: "es", glove: false, glare: true } }).as("ana"));
  assert.equal(s.getItem(LOCALE_KEY), "es");
  assert.equal(display(s).glove, false);
  assert.equal(display(s).contrast, true);
  assert.equal(s.getItem(GLOVE_CHOSEN_KEY), "1");
});

test("signing out gives the kiosk its own settings back, and keeps the text size", async () => {
  const s = memory({ [LOCALE_KEY]: "en" });
  await syncAccount(s, "ana", server({ ana: { ...NONE, locale: "es", glove: true, glare: true } }).as("ana"));
  s.setItem(DISPLAY_KEY, JSON.stringify({ ...display(s), size: "large" }));
  endAccount(s);
  assert.equal(s.getItem(LOCALE_KEY), "en");
  assert.equal(display(s).contrast, false);
  assert.equal(display(s).size, "large");
  assert.equal(s.getItem(GLOVE_CHOSEN_KEY), null);
});

test("the next person on a shared tablet never inherits the last one's settings", async () => {
  const s = memory();
  const api = server({ ana: { ...NONE, locale: "es", glare: true } });
  await syncAccount(s, "ana", api.as("ana"));
  await syncAccount(s, "bo", api.as("bo"));          // no sign-out in between
  assert.equal(s.getItem(LOCALE_KEY), null);
  assert.equal(display(s).contrast, false);
  assert.deepEqual(api.sent, [], "a device's settings are never written to a person's account by signing in");
});

test("with nobody signed in a choice stays on the device", async () => {
  const s = memory();
  recordChoice(s, { locale: "es" });
  const api = server();
  await syncAccount(s, "ana", api.as("ana"));
  assert.deepEqual(api.sent, []);
});

test("a choice made while signed in goes to the account", async () => {
  const s = memory();
  const api = server();
  await syncAccount(s, "ana", api.as("ana"));
  s.setItem(LOCALE_KEY, "es");
  recordChoice(s, { locale: "es" });
  await syncAccount(s, "ana", api.as("ana"));
  assert.deepEqual(api.sent, [{ locale: "es" }]);
  assert.equal(s.getItem(LOCALE_KEY), "es");
});

test("a choice made with no signal is kept and sent before the account is read again", async () => {
  const s = memory();
  const api = server({ ana: { ...NONE, locale: "en" } });
  await syncAccount(s, "ana", api.as("ana"));
  api.offline(true);
  s.setItem(LOCALE_KEY, "es");
  recordChoice(s, { locale: "es" });
  await syncAccount(s, "ana", api.as("ana"));
  assert.equal(s.getItem(LOCALE_KEY), "es", "offline keeps the cache");
  endAccount(s);
  api.offline(false);
  await syncAccount(s, "bo", api.as("bo"));
  assert.deepEqual(api.sent, [], "another person never sends it");
  await syncAccount(s, "ana", api.as("ana"));
  assert.deepEqual(api.sent, [{ locale: "es" }]);
  assert.equal(s.getItem(LOCALE_KEY), "es");
});

test("a refused choice is dropped, so the account still wins", async () => {
  const s = memory();
  const io: AccountIo = { get: async () => ({ ...NONE, locale: "en" }), put: async () => { throw Object.assign(new Error("no"), { status: 403 }); } };
  await syncAccount(s, "ana", io);
  recordChoice(s, { locale: "es" });
  await syncAccount(s, "ana", io);
  assert.equal(s.getItem(LOCALE_KEY), "en");
});

test("a company default of Spanish applies only where neither the person nor the device chose", async () => {
  const es: AccountIo = { get: async () => ({ ...NONE, default_locale: "es" }), put: async () => {} };
  const bare = memory();
  await syncAccount(bare, "ana", es);
  assert.equal(bare.getItem(LOCALE_KEY), "es");
  const chosen = memory({ [LOCALE_KEY]: "en" });
  await syncAccount(chosen, "ana", es);
  assert.equal(chosen.getItem(LOCALE_KEY), "en");
});

test("an answer that arrives after sign-out changes nothing", async () => {
  const s = memory({ [LOCALE_KEY]: "en" });
  await syncAccount(s, "ana", { get: async () => { endAccount(s); return { ...NONE, locale: "es" }; }, put: async () => {} });
  assert.equal(s.getItem(LOCALE_KEY), "en");
});

test("the language picked at sign-in is kept for the person, once, and not forever (brief 385)", async () => {
  const api = server({ ana: { ...NONE, locale: "en" } });
  const s = memory({ [LOCALE_KEY]: "es" });
  rememberSignInChoice(s, "es", 1_000);
  await syncAccount(s, "ana", api.as("ana"), 2_000);
  assert.deepEqual(api.sent, [{ locale: "es" }]);
  assert.equal(s.getItem(LOCALE_KEY), "es");
  await syncAccount(s, "ana", api.as("ana"), 3_000);
  assert.equal(api.sent.length, 1);

  const later = memory();
  rememberSignInChoice(later, "es", 1_000);
  const other = server({ bo: { ...NONE, locale: "en" } });
  await syncAccount(later, "bo", other.as("bo"), 1_000 + SIGN_IN_CHOICE_MS + 1);
  assert.deepEqual(other.sent, []);
  assert.equal(later.getItem(LOCALE_KEY), "en");
});

test("with nothing picked at sign-in the person's own setting wins", async () => {
  const api = server({ ana: { ...NONE, locale: "en" } });
  const s = memory({ [LOCALE_KEY]: "es" });
  await syncAccount(s, "ana", api.as("ana"), 2_000);
  assert.deepEqual(api.sent, []);
  assert.equal(s.getItem(LOCALE_KEY), "en");
});
