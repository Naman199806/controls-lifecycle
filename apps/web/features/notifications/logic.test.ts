import { test } from "node:test";
import assert from "node:assert/strict";
import {
  cadenceOf, canRetry, checkChannel, defaultPrefs, describeSchedule, formatSchedule, KINDS, logCounts, parseSchedule,
  statusTone, toBody, toForm, toggleChannel, unconfiguredPicks, validate, type Delivery, type Prefs,
} from "./logic";

test("persona defaults match store.notifications", () => {
  const eng = Object.fromEntries(defaultPrefs("engineer").map((p) => [p.kind, p]));
  assert.ok(eng.shift_end.enabled && eng.line_daily.enabled && !eng.plant_weekly.enabled);
  assert.equal(eng.line_daily.schedule, "daily 18:00");
  const mgr = Object.fromEntries(defaultPrefs("manager").map((p) => [p.kind, p]));
  assert.ok(mgr.plant_weekly.enabled && !mgr.shift_end.enabled);
  assert.equal(mgr.plant_weekly.schedule, "weekly mon 07:00");
  const mnt = Object.fromEntries(defaultPrefs("maintenance").map((p) => [p.kind, p]));
  assert.ok(mnt.my_work.enabled && mnt.shift_end.enabled);
  assert.deepEqual(mnt.my_work.channels, ["in_app", "email"]);
  for (const persona of ["engineer", "manager", "maintenance"] as const) {
    const prefs = defaultPrefs(persona);
    assert.deepEqual(prefs.map((p) => p.kind), KINDS);
    assert.ok(prefs.every((p) => !p.channels.includes("teams") && !p.channels.includes("slack")));   // opt-in
  }
  defaultPrefs("engineer")[0].channels.push("slack");
  assert.ok(!defaultPrefs("engineer")[0].channels.includes("slack"));                                    // copies
});

test("schedules round-trip and describe", () => {
  for (const s of ["shift_end", "immediate", "daily 18:00", "weekly mon 07:00"]) assert.equal(formatSchedule(parseSchedule(s)!), s);
  assert.equal(parseSchedule("daily 24:00"), null);
  assert.equal(parseSchedule("daily 6:00"), null);
  assert.equal(parseSchedule("weekly someday 07:00"), null);
  assert.equal(describeSchedule("daily 06:00"), "Daily at 06:00");
  assert.equal(describeSchedule("weekly fri 16:30"), "Fridays at 16:30");
  assert.equal(describeSchedule("shift_end"), "When each shift ends");
  assert.equal(cadenceOf("plant_weekly"), "weekly");
  assert.equal(cadenceOf("my_work"), "daily");
  assert.equal(cadenceOf("alert"), "immediate");
});

const PREFS: Prefs = { user_id: "u", persona: "engineer", quiet_hours: null, tz: "UTC", items: defaultPrefs("engineer") };

test("form: toForm, validate, toBody", () => {
  const f = toForm(PREFS);
  assert.equal(f.items.length, 5);
  assert.deepEqual(f.quiet, { on: false, start: "22:00", end: "06:00" });
  assert.deepEqual(validate(f), {});
  f.items[1] = { ...f.items[1], schedule: "daily 25:00" };
  f.items[0] = { ...f.items[0], channels: [] };
  f.items[2] = { ...f.items[2], schedule: "daily 07:00" };                  // weekly kind, daily schedule
  f.quiet = { on: true, start: "06:00", end: "06:00" };
  f.tz = " ";
  assert.deepEqual(Object.keys(validate(f)).sort(), ["line_daily", "plant_weekly", "quiet", "shift_end", "tz"]);
  const g = toForm({ ...PREFS, quiet_hours: { start: "22:00", end: "06:00" }, tz: "Europe/Berlin" });
  const body = toBody(g);
  assert.deepEqual(body.quiet_hours, { start: "22:00", end: "06:00" });
  assert.equal(body.tz, "Europe/Berlin");
  assert.deepEqual(Object.keys(body.items[0]).sort(), ["channels", "enabled", "kind", "schedule"]);   // no source
  g.quiet.on = false;
  assert.equal(toBody(g).quiet_hours, null);
});

test("channel toggles keep a stable order; unconfigured team channels are flagged", () => {
  assert.deepEqual(toggleChannel(["email"], "in_app"), ["in_app", "email"]);
  assert.deepEqual(toggleChannel(["in_app", "email"], "email"), ["in_app"]);
  const f = toForm(PREFS);
  f.items[0].channels = ["in_app", "teams"];
  f.items[1] = { ...f.items[1], enabled: false, channels: ["slack"] };      // off: not flagged
  assert.deepEqual(unconfiguredPicks(f, new Set()), ["teams", "email"]);      // alerts go by email too
  assert.deepEqual(unconfiguredPicks(f, new Set(["teams"])), ["email"]);
  assert.deepEqual(unconfiguredPicks(f, new Set(["teams", "email"])), []);
});

test("channel settings are checked like the API", () => {
  assert.equal(checkChannel("email", { host: "smtp.example.com", sender: "plant@example.com", password_env: "SMTP_PASSWORD" }), null);
  assert.match(checkChannel("email", { host: "smtp example", sender: "a@b.co" })!, /host/);
  assert.match(checkChannel("email", { host: "smtp.example.com", sender: "nope" })!, /Sender/);
  assert.match(checkChannel("email", { host: "smtp.example.com", sender: "a@b.co", password_env: "pw" })!, /env var/);
  assert.equal(checkChannel("teams", { webhook_url: "https://acme.webhook.office.com/x" }), null);
  assert.equal(checkChannel("slack", { webhook_url: "https://hooks.slack.com/services/x" }), null);
  assert.match(checkChannel("slack", { webhook_url: "http://hooks.slack.com/x" })!, /https/);
  assert.ok(checkChannel("slack", { webhook_url: "https://hooks.slack.com.evil.example/x" }));
  assert.ok(checkChannel("teams", { webhook_url: "https://10.0.0.5/x" }));
  assert.ok(checkChannel("teams", { webhook_url: "not a url" }));
});

const row = (status: Delivery["status"]): Delivery => ({
  id: status, user_id: null, kind: "shift_end", channel: "teams", subject: "s", body: "", status, attempts: 0, error: null,
  figures: [], summary: [], ai_label: null, link: null, created_at: "2026-12-08T14:05:00Z", sent_at: null, read_at: null,
});

test("delivery log helpers", () => {
  const items = [row("sent"), row("failed"), row("failed"), row("held"), row("pending")];
  assert.deepEqual(logCounts(items), { pending: 1, sent: 1, failed: 2, held: 1, bundled: 0 });
  assert.equal(statusTone("failed"), "danger");
  assert.equal(statusTone("sent"), "success");
  assert.ok(canRetry(row("failed")) && !canRetry(row("sent")) && !canRetry(row("pending")));
});

// ---- brief 204 -------------------------------------------------------------------------------------------------

import { channelState, checkModes, DEFAULT_MODES, statusText, type ChannelSettings } from "./logic";

const chan = (over: Partial<ChannelSettings>): ChannelSettings =>
  ({ channel: "slack", enabled: false, configured: true, config: {}, updated_at: "2026-12-01T00:00:00Z", tested_at: null, last_test: null, live: false, ...over });

test("a channel moves from saved to tested to on, and only the next step is offered", () => {
  assert.equal(channelState(chan({ configured: false })), "not_set_up");
  assert.equal(channelState(chan({})), "needs_test");
  assert.equal(channelState(chan({ last_test: { ok: false, error: "slack: HTTP 404" } })), "test_failed");
  assert.equal(channelState(chan({ tested_at: "2026-12-01T00:05:00Z", last_test: { ok: true } })), "ready");
  assert.equal(channelState(chan({ enabled: true, tested_at: "2026-12-01T00:05:00Z", live: true })), "on");
});

test("sms settings are checked like the API: provider id, number, a token variable (never the token)", () => {
  const ok = { account_sid: "AC12345678", from_number: "+15550001111", auth_token_env: "SMS_AUTH_TOKEN" };
  assert.equal(checkChannel("sms", ok), null);
  assert.match(checkChannel("sms", { ...ok, from_number: "5550001111" }) ?? "", /\+15551234567/);
  assert.match(checkChannel("sms", { ...ok, auth_token_env: "my secret token" }) ?? "", /env var/);
  assert.match(checkChannel("sms", { ...ok, account_sid: "" }) ?? "", /account/);
});

test("my modes: sensible defaults, the inbox cannot be turned off, text needs my own number", () => {
  assert.deepEqual(DEFAULT_MODES, { in_app: "everything", email: "assigned", sms: "off", teams: "off", slack: "off" });
  assert.equal(checkModes({ modes: { ...DEFAULT_MODES }, phone: null }), null);
  assert.match(checkModes({ modes: { ...DEFAULT_MODES, in_app: "off" }, phone: null }) ?? "", /always on/);
  assert.match(checkModes({ modes: { ...DEFAULT_MODES, sms: "assigned" }, phone: null }) ?? "", /mobile number/);
  assert.match(checkModes({ modes: { ...DEFAULT_MODES }, phone: "555" }) ?? "", /\+1555/);
  assert.equal(checkModes({ modes: { ...DEFAULT_MODES, sms: "assigned" }, phone: "+15551234567" }), null);
});

test("the delivery log says retried, not just sent", () => {
  const d = (over: Partial<Delivery>) => ({ status: "sent", attempts: 1, ...over }) as Delivery;
  assert.equal(statusText(d({})), "Sent");
  assert.equal(statusText(d({ attempts: 3 })), "Sent after 3 tries");
  assert.equal(statusText(d({ status: "pending", attempts: 2 })), "Retrying");
  assert.equal(statusText(d({ status: "failed", attempts: 5 })), "Failed");
});
