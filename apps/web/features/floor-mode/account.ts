/** Floor settings follow the person (brief 319). The browser's saved values are only a cache of the signed-in person's
 *  account; the account wins at sign-in. What the device had before is held aside and given back at sign-out, so a
 *  shared kiosk keeps its own setting and the next person never inherits the last one's. A choice made with no signal
 *  waits, under that person's id, and is sent before their account is read again. Pure: storage and API are passed in. */
import { DISPLAY_KEY, parseDisplay } from "../floor/display";
import type { SettingsChoice } from "../../lib/settings-choice";
import { GLOVE_CHOSEN_KEY } from "./prefs";

export const LOCALE_KEY = "rl.locale";
const DEVICE_KEY = "racklore.floor.device.v1";
const PENDING_KEY = "racklore.floor.pending.v1";
const SIGN_IN_KEY = "racklore.signin.locale.v1";
/** How long a language picked at sign-in waits for its sign-in (a mailed link is good for about this long). */
export const SIGN_IN_CHOICE_MS = 2 * 3_600_000;

export type Choice = SettingsChoice;
export interface AccountSettings { locale: "en" | "es" | null; glove: boolean | null; glare: boolean | null; default_locale: "en" | "es" }
export interface AccountIo { get(): Promise<AccountSettings>; put(c: Choice): Promise<unknown> }
export interface Store { getItem(k: string): string | null; setItem(k: string, v: string): void; removeItem(k: string): void }

interface Held { owner: string; locale: string | null; display: string | null; chosen: string | null }

function json<T>(store: Store, key: string): T | null {
  try { return JSON.parse(store.getItem(key) ?? "null") as T | null; } catch { return null; }
}
const put = (store: Store, key: string, value: string | null) => (value === null ? store.removeItem(key) : store.setItem(key, value));
const held = (store: Store) => json<Held>(store, DEVICE_KEY);
const pendingAll = (store: Store) => json<Record<string, Choice>>(store, PENDING_KEY) ?? {};
const pendingFor = (store: Store, who: string): Choice => pendingAll(store)[who] ?? {};

function setPending(store: Store, who: string, c: Choice): void {
  const all = { ...pendingAll(store), [who]: c };
  if (!Object.keys(c).length) delete all[who];
  put(store, PENDING_KEY, Object.keys(all).length ? JSON.stringify(all) : null);
}

/** Give the device its own settings back. Text size and the light sensor are the device's anyway and stay. */
export function endAccount(store: Store): void {
  const h = held(store);
  if (!h) return;
  const now = parseDisplay(store.getItem(DISPLAY_KEY));
  const own = parseDisplay(h.display);
  const untouched = h.display === null && now.size === "normal" && !now.auto;
  put(store, DISPLAY_KEY, untouched ? null : JSON.stringify({ ...now, contrast: own.contrast, glove: own.glove }));
  put(store, LOCALE_KEY, h.locale);
  put(store, GLOVE_CHOSEN_KEY, h.chosen);
  store.removeItem(DEVICE_KEY);
}

function beginAccount(store: Store, who: string): void {
  if (held(store)?.owner === who) return;
  endAccount(store);
  const h: Held = { owner: who, locale: store.getItem(LOCALE_KEY), display: store.getItem(DISPLAY_KEY), chosen: store.getItem(GLOVE_CHOSEN_KEY) };
  store.setItem(DEVICE_KEY, JSON.stringify(h));
}

function apply(store: Store, s: AccountSettings): void {
  if (s.locale) store.setItem(LOCALE_KEY, s.locale);
  else if (s.default_locale === "es" && store.getItem(LOCALE_KEY) === null) store.setItem(LOCALE_KEY, "es");
  if (s.glove !== null || s.glare !== null) {
    const d = parseDisplay(store.getItem(DISPLAY_KEY));
    store.setItem(DISPLAY_KEY, JSON.stringify({ ...d, glove: s.glove ?? d.glove, contrast: s.glare ?? d.contrast }));
  }
  if (s.glove !== null) store.setItem(GLOVE_CHOSEN_KEY, "1");
}

/** A switch was flipped. Kept for whoever is signed in here; with nobody signed in it is the device's own. */
export function recordChoice(store: Store, c: Choice): void {
  const who = held(store)?.owner;
  if (who) setPending(store, who, { ...pendingFor(store, who), ...c });
}

/** A 4xx will not succeed later (except an expired session or a rate limit), so it must not override the account. */
const refused = (e: unknown) => {
  const status = (e as { status?: number } | null)?.status ?? 0;
  return status >= 400 && status < 500 && status !== 401 && status !== 429;
};

/** Brief 385: the language switch on the first pages. Nobody may be signed in yet, so it waits for who does. */
export function rememberSignInChoice(store: Store, locale: "en" | "es", now = Date.now()): void {
  store.setItem(SIGN_IN_KEY, JSON.stringify({ locale, at: now }));
}

function takeSignInChoice(store: Store, who: string, now: number): void {
  const c = json<{ locale: "en" | "es"; at: number }>(store, SIGN_IN_KEY);
  if (!c) return;
  store.removeItem(SIGN_IN_KEY);
  if (now - c.at <= SIGN_IN_CHOICE_MS) setPending(store, who, { ...pendingFor(store, who), locale: c.locale });
}

export async function pushPending(store: Store, who: string, io: AccountIo): Promise<void> {
  const sending = pendingFor(store, who);
  if (!Object.keys(sending).length) return;
  try { await io.put(sending); } catch (e) { if (!refused(e)) return; }
  // Keep anything changed again while this was on its way.
  const left = Object.entries(pendingFor(store, who)).filter(([k, v]) => sending[k as keyof Choice] !== v);
  setPending(store, who, Object.fromEntries(left));
}

/** Sign-in, and every time the signal comes back: send what waits, then take the account's settings. */
export async function syncAccount(store: Store, who: string, io: AccountIo, now = Date.now()): Promise<void> {
  beginAccount(store, who);
  takeSignInChoice(store, who, now);
  await pushPending(store, who, io);
  let account: AccountSettings;
  try { account = await io.get(); } catch { return; }          // no signal: the cache stands
  if (held(store)?.owner !== who) return;                      // signed out, or someone else signed in meanwhile
  const waiting = pendingFor(store, who);
  apply(store, { ...account, ...waiting });
}
