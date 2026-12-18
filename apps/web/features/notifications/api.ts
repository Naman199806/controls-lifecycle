/**
 * Notification services (brief 109): /me/notifications, /me/inbox, /notifications/channels, /notifications/deliveries.
 * Offline (no API configured) they run on a small in-browser mock seeded with a realistic delivery log, so the
 * settings page works in demo mode. Shapes are local until main.py registers the router and
 * contracts/openapi.json is regenerated (PR integration notes).
 */
import { api, API_CONFIGURED } from "@/lib/api";
import type { Persona } from "@/features/personas/logic";
import { DEFAULT_MODES, defaultPrefs, type ChannelSettings, type Delivery, type DeliveryStatus, type Mode, type Modes, type Prefs, type SettingsChannel } from "./logic";

const enc = encodeURIComponent;
type Body = ReturnType<typeof import("./logic").toBody>;

// ---- offline mock -------------------------------------------------------------------------------------------

interface MockDb { prefs: Prefs | null; channels: Record<SettingsChannel, ChannelSettings>; log: Delivery[]; modes: Modes; safetyIgnoresQuiet: boolean }
let db: MockDb | null = null;

const FIGS = [
  { id: "output", label: "Output", text: "Output 3600 good units of 4000 planned (90.0%)", value: 3600, source: "rules.shift.rollup: MES counts and stops; OEE per ISO 22400-2 (rules.kpi)" },
  { id: "downtime", label: "Unplanned downtime", text: "Unplanned downtime 40 min in 2 stops", value: 40, source: "rules.shift.rollup" },
  { id: "incidents", label: "Incidents", text: "Incidents opened 2, resolved 1, open now 1", value: 2, source: "incident log (brief 88)" },
  { id: "voice", label: "Voice entries", text: "Voice entries 3", value: 3, source: 'incident timeline entries made by the voice button (data.via = "voice")' },
];

const row0 = (i: number): Delivery => row(i, {});
function row(i: number, over: Partial<Delivery>): Delivery {
  const at = new Date(Date.UTC(2026, 11, 8, 14, 5 - i)).toISOString();
  return {
    id: `mock-dlv-${i}`, user_id: "00000000-0000-7000-8000-00000000me01", kind: "shift_end", channel: "email",
    subject: "End of shift: Filler line 1, Early", body: FIGS.map((f) => `[${f.id}] ${f.text}`).join("\n"), status: "sent",
    attempts: 1, error: null, figures: FIGS, summary: [], ai_label: "Figures from fixed rules", link: "/lines/line-a1/shift",
    created_at: at, sent_at: at, read_at: null, ...over,
  };
}

function seed(): MockDb {
  const ch = (channel: SettingsChannel, configured: boolean, config: Record<string, unknown>): ChannelSettings =>
    ({ channel, enabled: configured, configured, config, updated_at: configured ? "2026-12-01T08:00:00Z" : null,
       tested_at: configured ? "2026-12-01T08:05:00Z" : null, last_test: configured ? { ok: true, at: "2026-12-01T08:05:00Z" } : null, live: configured });
  return {
    prefs: null,
    modes: { modes: { ...DEFAULT_MODES }, phone: null },
    safetyIgnoresQuiet: false,
    channels: {
      email: ch("email", true, { host: "smtp.plant.example", port: 587, sender: "reports@plant.example", username: "reports", password_env: "SMTP_PASSWORD", starttls: true }),
      teams: ch("teams", true, { webhook_url: "https://acme.webhook.office.com/…f3a9c1" }),
      slack: ch("slack", false, {}),
      sms: ch("sms", false, {}),
    },
    log: [
      row(0, { channel: "in_app" }),
      row(1, {}),
      row(2, { channel: "teams", user_id: null, status: "failed", attempts: 2, error: "teams: HTTP 502", sent_at: null }),
      row(3, { kind: "alert", channel: "in_app", subject: "Critical fault: Filler down", figures: [], summary: [{ text: "Critical fault on Filler 1 (F-231): Filler down.", cites: [] }] }),
      row(4, { kind: "alert", channel: "email", subject: "Spare below minimum: 1756-L73/B", status: "held", sent_at: null, attempts: 0,
        figures: [{ id: "on-hand", label: "On hand", text: "1756-L73/B: 1 on hand, minimum 2", value: 1, source: "storeroom" }] }),
      row(5, { kind: "my_work", channel: "email", subject: "My work today: Filler line 1", user_id: "0193b000-0000-7000-8000-0000000000a3",
        figures: [{ id: "due-today", label: "Actions due today", text: "Actions due today 2", value: 2, source: "incident actions" }] }),
      // The same jam three times (brief 258): the inbox folds these into one row.
      ...[["13:10", 7], ["13:42", 8], ["14:02", 9]].map(([hm, i]) => {
        const at = `2026-12-08T${hm}:00.000Z`;
        return row(i as number, { kind: "alert", channel: "in_app", subject: "Filler 2 jam on Filler line 1", link: "/lines/line-a1", figures: [], created_at: at, sent_at: at });
      }),
      row(6, { kind: "line_daily", channel: "slack", user_id: null, subject: "Daily line digest: Filler line 1", status: "failed", attempts: 0,
        error: "slack is not configured for this company", sent_at: null }),
    ],
  };
}

const mock = () => (db ??= seed());
export function resetNotificationsMock(): void { db = null; }
const pause = () => new Promise((r) => setTimeout(r, 60));

// ---- services -----------------------------------------------------------------------------------------------

export async function getMyNotifications(persona: Persona): Promise<Prefs> {
  if (!API_CONFIGURED) {
    await pause();
    return mock().prefs ?? { user_id: "me", persona, items: defaultPrefs(persona), quiet_hours: null, tz: "UTC" };
  }
  return api.get<Prefs>("/me/notifications");
}

export async function saveMyNotifications(body: Body, persona: Persona): Promise<Prefs> {
  if (!API_CONFIGURED) {
    const d = mock();
    d.prefs = { user_id: "me", persona, items: body.items.map((x) => ({ ...x, source: "chosen" as const })), quiet_hours: body.quiet_hours, tz: body.tz };
    return d.prefs;
  }
  return api.put<Prefs>("/me/notifications", { body });
}

export async function resetMyNotifications(persona: Persona): Promise<Prefs> {
  if (!API_CONFIGURED) { mock().prefs = null; return getMyNotifications(persona); }
  return api.delete<Prefs>("/me/notifications");
}

export async function listChannels(): Promise<ChannelSettings[]> {
  if (!API_CONFIGURED) { await pause(); return Object.values(mock().channels); }
  return (await api.get<{ items: ChannelSettings[] }>("/notifications/channels")).items;
}

function maskUrl(url: string): string {
  try { const u = new URL(url); return `${u.protocol}//${u.hostname}/…${url.slice(-6)}`; } catch { return ""; }
}

export async function saveChannel(channel: SettingsChannel, config: Record<string, unknown>, enabled = false): Promise<ChannelSettings> {
  if (!API_CONFIGURED) {
    const shown = channel === "email" || channel === "sms" ? { ...(channel === "email" ? { port: 587, starttls: true } : {}), ...config } : { webhook_url: maskUrl(String(config.webhook_url ?? "")) };
    // Like the server: new settings are saved off and untested.
    const c: ChannelSettings = { channel, enabled: false, configured: true, config: shown, updated_at: new Date().toISOString(), tested_at: null, last_test: null, live: false };
    mock().channels[channel] = c;
    return c;
  }
  return api.put<ChannelSettings>(`/notifications/channels/${enc(channel)}`, { body: { enabled, config } });
}

/** Queue one test message; the worker sends it within a minute and the channel's ``last_test`` shows the result. */
export async function testChannel(channel: SettingsChannel): Promise<Delivery> {
  if (!API_CONFIGURED) {
    const d = mock();
    const c = d.channels[channel];
    const at = new Date().toISOString();
    d.channels[channel] = { ...c, tested_at: at, last_test: { ok: true, at } };
    const row = { ...row0(d.log.length + 1), kind: "test" as const, channel, subject: "Racklore test message", body: "Test message from the demo. Nothing was sent.", figures: [], summary: [], user_id: null, ai_label: null, link: null };
    d.log.unshift(row);
    return row;
  }
  return api.post<Delivery>(`/notifications/channels/${enc(channel)}/test`);
}

export async function setChannelEnabled(channel: SettingsChannel, enabled: boolean): Promise<ChannelSettings> {
  if (!API_CONFIGURED) {
    const c = mock().channels[channel];
    if (enabled && !c.tested_at) throw new Error("Send a test message first.");
    mock().channels[channel] = { ...c, enabled, live: enabled && !!c.tested_at };
    return mock().channels[channel];
  }
  return api.put<ChannelSettings>(`/notifications/channels/${enc(channel)}/enabled`, { body: { enabled } });
}

export async function getSafetySetting(): Promise<boolean> {
  if (!API_CONFIGURED) return mock().safetyIgnoresQuiet;
  return (await api.get<{ safety_ignores_quiet: boolean }>("/notifications/settings")).safety_ignores_quiet;
}

export async function setSafetySetting(v: boolean): Promise<boolean> {
  if (!API_CONFIGURED) { mock().safetyIgnoresQuiet = v; return v; }
  return (await api.put<{ safety_ignores_quiet: boolean }>("/notifications/settings", { body: { safety_ignores_quiet: v } })).safety_ignores_quiet;
}

export async function getMyModes(): Promise<Modes> {
  if (!API_CONFIGURED) { await pause(); return mock().modes; }
  return api.get<Modes>("/me/notification-modes");
}

export async function saveMyModes(modes: Record<string, Mode>, phone: string | null): Promise<Modes> {
  if (!API_CONFIGURED) { mock().modes = { modes: { ...mock().modes.modes, ...modes }, phone: phone ?? mock().modes.phone }; return mock().modes; }
  return api.put<Modes>("/me/notification-modes", { body: { modes, phone } });
}

/** The unsubscribe link in an email: no login. ``preview`` changes nothing; ``confirm`` turns the channel off. */
export async function previewUnsubscribe(token: string): Promise<{ channel: string; done: boolean }> {
  return api.get<{ channel: string; done: boolean }>(`/public/unsubscribe?token=${enc(token)}`);
}

export async function confirmUnsubscribe(token: string): Promise<{ channel: string; done: boolean }> {
  return api.post<{ channel: string; done: boolean }>("/public/unsubscribe", { body: { token } });
}

export async function removeChannel(channel: SettingsChannel): Promise<void> {
  if (!API_CONFIGURED) { mock().channels[channel] = { channel, enabled: false, configured: false, config: {}, updated_at: null, tested_at: null, last_test: null, live: false }; return; }
  await api.delete(`/notifications/channels/${enc(channel)}`);
}

export async function listDeliveries(status?: DeliveryStatus | null): Promise<{ items: Delivery[]; next_cursor: string | null }> {
  if (!API_CONFIGURED) { await pause(); return { items: mock().log.filter((d) => !status || d.status === status), next_cursor: null }; }
  const q = `?limit=50${status ? `&status=${enc(status)}` : ""}`;          // the last 50
  return api.get<{ items: Delivery[]; next_cursor: string | null }>(`/notifications/deliveries${q}`);
}

export async function retryDelivery(id: string): Promise<Delivery> {
  if (!API_CONFIGURED) {
    const d = mock().log.find((x) => x.id === id);
    if (!d) throw new Error("Delivery not found");
    d.status = "pending";
    return d;
  }
  return api.post<Delivery>(`/notifications/deliveries/${enc(id)}/retry`);
}

export async function getInbox(unread = false): Promise<{ items: Delivery[]; unread: number }> {
  if (!API_CONFIGURED) {
    await pause();
    const mine = mock().log.filter((d) => d.channel === "in_app" && d.status === "sent");
    return { items: mine.filter((d) => !unread || !d.read_at), unread: mine.filter((d) => !d.read_at).length };
  }
  return api.get<{ items: Delivery[]; unread: number }>(`/me/inbox${unread ? "?unread=true" : ""}`);
}

export async function markRead(id: string): Promise<void> {
  if (!API_CONFIGURED) { const d = mock().log.find((x) => x.id === id); if (d) d.read_at = new Date().toISOString(); return; }
  await api.post(`/me/inbox/${enc(id)}/read`);
}
