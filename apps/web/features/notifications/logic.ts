/**
 * Notifications (brief 109): pure rules for the settings page, unit-tested. Mirrors store.notifications:
 * kinds, channels, persona defaults and schedule text ("shift_end", "immediate", "daily HH:MM",
 * "weekly mon HH:MM"). The API is the authority; these rules only shape the form and catch mistakes early.
 */
import type { Persona } from "@/features/personas/logic";

export type NotificationKind = "shift_end" | "line_daily" | "plant_weekly" | "my_work" | "alert";
export type DeliveryKind = NotificationKind | "alert_digest" | "oem_monthly" | "event" | "digest" | "test";
export type Channel = "in_app" | "email" | "teams" | "slack";
export type SettingsChannel = "email" | "teams" | "slack" | "sms";
/** Everything a delivery can go out on (a schedule preference cannot name SMS). */
export type DeliveryChannel = Channel | "sms";
export type DeliveryStatus = "pending" | "sent" | "failed" | "held" | "bundled";

export const KINDS: NotificationKind[] = ["shift_end", "line_daily", "plant_weekly", "my_work", "alert"];
export const CHANNELS: Channel[] = ["in_app", "email", "teams", "slack"];
export const WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
export type Weekday = (typeof WEEKDAYS)[number];

export const CHANNEL_LABEL: Record<DeliveryChannel, string> = { in_app: "In app", email: "Email", teams: "Teams", slack: "Slack", sms: "Text message" };
export const WEEKDAY_LABEL: Record<Weekday, string> = {
  mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday",
};

export const KIND_INFO: Record<NotificationKind, { label: string; who: string; when: string }> = {
  shift_end: { label: "End-of-shift report", who: "Line owner and the next shift", when: "When each shift ends (line calendar)" },
  line_daily: { label: "Daily line digest", who: "Line owner", when: "Daily at a time you pick" },
  plant_weekly: { label: "Weekly plant story", who: "Manager", when: "Weekly on a day and time you pick" },
  my_work: { label: "My work today", who: "Maintenance", when: "Daily, 06:00 by default" },
  alert: { label: "Alerts", who: "Everyone on the line", when: "Immediately: critical fault, service bulletin, spare below minimum" },
};

export const KIND_LABEL: Record<DeliveryKind, string> = {
  ...Object.fromEntries(KINDS.map((k) => [k, KIND_INFO[k].label])) as Record<NotificationKind, string>,
  alert_digest: "Alert digest",
  oem_monthly: "Monthly OEM stats",
  event: "Ticket update",
  digest: "Digest",
  test: "Test message",
};

export interface Pref { kind: NotificationKind; enabled: boolean; channels: Channel[]; schedule: string; source?: "default" | "chosen" }
export interface Prefs {
  user_id: string;
  persona: Persona;
  items: (Pref & { label?: string; who?: string; when?: string })[];
  quiet_hours: { start: string; end: string } | null;
  tz: string;
}

export interface Figure { id: string; label: string; text: string; value?: unknown; source: string }
export interface Delivery {
  id: string;
  user_id: string | null;
  kind: DeliveryKind;
  channel: DeliveryChannel;
  subject: string;
  body: string;
  status: DeliveryStatus;
  attempts: number;
  /** Needed more than one try, or is waiting for its next try. */
  retried?: boolean;
  next_attempt_at?: string | null;
  error: string | null;
  figures: Figure[];
  summary: { text: string; cites: string[] }[];
  ai_label: string | null;
  link: string | null;
  created_at: string;
  sent_at: string | null;
  read_at: string | null;
}

// ---- defaults (same table as store.notifications.DEFAULTS) ----------------------------------------------------

const p = (kind: NotificationKind, enabled: boolean, channels: Channel[], schedule: string): Pref => ({ kind, enabled, channels, schedule, source: "default" });

export const DEFAULTS: Record<Persona, Pref[]> = {
  engineer: [p("shift_end", true, ["in_app", "email"], "shift_end"), p("line_daily", true, ["in_app", "email"], "daily 18:00"),
    p("plant_weekly", false, ["email"], "weekly mon 07:00"), p("my_work", false, ["in_app"], "daily 06:00"),
    p("alert", true, ["in_app", "email"], "immediate")],
  manager: [p("shift_end", false, ["in_app"], "shift_end"), p("line_daily", false, ["in_app"], "daily 18:00"),
    p("plant_weekly", true, ["in_app", "email"], "weekly mon 07:00"), p("my_work", false, ["in_app"], "daily 06:00"),
    p("alert", true, ["in_app"], "immediate")],
  maintenance: [p("shift_end", true, ["in_app"], "shift_end"), p("line_daily", false, ["in_app"], "daily 18:00"),
    p("plant_weekly", false, ["email"], "weekly mon 07:00"), p("my_work", true, ["in_app", "email"], "daily 06:00"),
    p("alert", true, ["in_app", "email"], "immediate")],
  quality: [p("shift_end", true, ["in_app", "email"], "shift_end"), p("line_daily", true, ["in_app"], "daily 18:00"),
    p("plant_weekly", false, ["email"], "weekly mon 07:00"), p("my_work", true, ["in_app"], "daily 06:00"),
    p("alert", true, ["in_app", "email"], "immediate")],
  controls: [p("shift_end", true, ["in_app"], "shift_end"), p("line_daily", false, ["in_app"], "daily 18:00"),
    p("plant_weekly", false, ["email"], "weekly mon 07:00"), p("my_work", true, ["in_app", "email"], "daily 06:00"),
    p("alert", true, ["in_app", "email"], "immediate")],
};

export function defaultPrefs(persona: Persona): Pref[] {
  return (DEFAULTS[persona] ?? DEFAULTS.engineer).map((x) => ({ ...x, channels: [...x.channels] }));
}

// ---- schedules -----------------------------------------------------------------------------------------------

export type Schedule =
  | { every: "shift_end" } | { every: "immediate" }
  | { every: "daily"; at: string }
  | { every: "weekly"; day: Weekday; at: string };

const HM = /^([01]\d|2[0-3]):([0-5]\d)$/;

export const isTime = (v: string) => HM.test(v);

/** The cadence each kind allows (the API refuses anything else). */
export function cadenceOf(kind: NotificationKind): Schedule["every"] {
  if (kind === "shift_end") return "shift_end";
  if (kind === "alert") return "immediate";
  if (kind === "plant_weekly") return "weekly";
  return "daily";
}

export function parseSchedule(text: string): Schedule | null {
  const parts = (text || "").trim().toLowerCase().split(/\s+/);
  if (parts.length === 1 && (parts[0] === "shift_end" || parts[0] === "immediate")) return { every: parts[0] };
  if (parts.length === 2 && parts[0] === "daily" && isTime(parts[1])) return { every: "daily", at: parts[1] };
  if (parts.length === 3 && parts[0] === "weekly" && (WEEKDAYS as readonly string[]).includes(parts[1]) && isTime(parts[2])) {
    return { every: "weekly", day: parts[1] as Weekday, at: parts[2] };
  }
  return null;
}

export function formatSchedule(s: Schedule): string {
  if (s.every === "daily") return `daily ${s.at}`;
  if (s.every === "weekly") return `weekly ${s.day} ${s.at}`;
  return s.every;
}

/** "Daily at 18:00", "Mondays at 07:00", "When each shift ends", "Immediately". */
export function describeSchedule(text: string): string {
  const s = parseSchedule(text);
  if (!s) return text;
  if (s.every === "shift_end") return "When each shift ends";
  if (s.every === "immediate") return "Immediately";
  if (s.every === "daily") return `Daily at ${s.at}`;
  return `${WEEKDAY_LABEL[s.day]}s at ${s.at}`;
}

// ---- the form -------------------------------------------------------------------------------------------------

export interface PrefsForm { items: Pref[]; quiet: { on: boolean; start: string; end: string }; tz: string }

export function toForm(prefs: Prefs): PrefsForm {
  const byKind = new Map(prefs.items.map((x) => [x.kind, x]));
  return {
    items: KINDS.map((k) => { const x = byKind.get(k) ?? defaultPrefs(prefs.persona).find((d) => d.kind === k)!; return { kind: k, enabled: x.enabled, channels: [...x.channels], schedule: x.schedule, source: x.source }; }),
    quiet: prefs.quiet_hours ? { on: true, ...prefs.quiet_hours } : { on: false, start: "22:00", end: "06:00" },
    tz: prefs.tz || "UTC",
  };
}

export function toggleChannel(channels: Channel[], c: Channel): Channel[] {
  return channels.includes(c) ? channels.filter((x) => x !== c) : CHANNELS.filter((x) => x === c || channels.includes(x));
}

/** Field errors keyed by kind (or "quiet" / "tz"); empty when the form can be saved. */
export function validate(form: PrefsForm): Record<string, string> {
  const out: Record<string, string> = {};
  for (const it of form.items) {
    const s = parseSchedule(it.schedule);
    if (!s || s.every !== cadenceOf(it.kind)) out[it.kind] = "Pick a valid time (HH:MM).";
    else if (it.enabled && it.channels.length === 0) out[it.kind] = "Pick at least one channel, or turn it off.";
  }
  if (form.quiet.on) {
    if (!isTime(form.quiet.start) || !isTime(form.quiet.end)) out.quiet = "Quiet hours need a start and an end (HH:MM).";
    else if (form.quiet.start === form.quiet.end) out.quiet = "Quiet hours must start and end at different times.";
  }
  if (!form.tz.trim() || form.tz.length > 64) out.tz = "Enter a time zone like Europe/Berlin.";
  return out;
}

export function toBody(form: PrefsForm) {
  return {
    items: form.items.map(({ kind, enabled, channels, schedule }) => ({ kind, enabled, channels, schedule })),
    quiet_hours: form.quiet.on ? { start: form.quiet.start, end: form.quiet.end } : null,
    tz: form.tz.trim(),
  };
}

/** Teams/Slack picked by the member but not configured by an admin: the message would fail. */
export function unconfiguredPicks(form: PrefsForm, configured: Set<SettingsChannel>): SettingsChannel[] {
  const picked = new Set<SettingsChannel>();
  for (const it of form.items) if (it.enabled) for (const c of it.channels) if (c !== "in_app") picked.add(c);
  return [...picked].filter((c) => !configured.has(c));
}

// ---- channels (admin) ------------------------------------------------------------------------------------------

export interface ChannelTest { ok: boolean; error?: string | null; at?: string }
export interface ChannelSettings {
  channel: SettingsChannel; enabled: boolean; configured: boolean; config: Record<string, unknown>; updated_at: string | null;
  /** A test message worked with these settings. Nothing leaves Racklore before that and before an admin turns it on. */
  tested_at?: string | null; last_test?: ChannelTest | null; live?: boolean;
}

export type ChannelState = "not_set_up" | "needs_test" | "test_failed" | "ready" | "on";

/** Where a channel stands: saved, tested, on. The page only offers the next step that is allowed. */
export function channelState(c: ChannelSettings): ChannelState {
  if (!c.configured) return "not_set_up";
  if (c.live || (c.enabled && c.tested_at)) return "on";
  if (c.tested_at) return "ready";
  return c.last_test && c.last_test.ok === false ? "test_failed" : "needs_test";
}

export const CHANNEL_STATE_LABEL: Record<ChannelState, string> = {
  not_set_up: "Not set up", needs_test: "Send a test", test_failed: "Test failed", ready: "Tested, turned off", on: "On",
};

const WEBHOOK_HOSTS: Record<"teams" | "slack", (host: string) => boolean> = {
  teams: (h) => h.endsWith(".webhook.office.com") || h.endsWith(".logic.azure.com") || h.endsWith(".environment.api.powerplatform.com"),
  slack: (h) => h === "hooks.slack.com",
};

/** Same checks as the API (it re-checks): https on the vendor's webhook host; no SMTP password, only its env var. */
export function checkChannel(channel: SettingsChannel, config: Record<string, string>): string | null {
  if (channel === "sms") {
    if (!/^[A-Za-z0-9]{8,64}$/.test(config.account_sid ?? "")) return "Enter the provider account id.";
    if (!/^\+[0-9]{7,15}$/.test(config.from_number ?? "")) return "The sending number looks like +15551234567.";
    if (!/^[A-Z][A-Z0-9_]{1,63}$/.test(config.auth_token_env ?? "")) return "The token variable is an env var name like SMS_AUTH_TOKEN.";
    return null;
  }
  if (channel === "email") {
    if (!/^[A-Za-z0-9.-]+$/.test(config.host ?? "")) return "Enter the SMTP host name.";
    const port = Number(config.port || 587);
    if (!Number.isInteger(port) || port < 1 || port > 65535) return "Port must be 1-65535.";
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(config.sender ?? "")) return "Sender must be an email address.";
    if (config.password_env && !/^[A-Z][A-Z0-9_]{1,63}$/.test(config.password_env)) return "Password variable must be an env var name like SMTP_PASSWORD.";
    return null;
  }
  let url: URL;
  try { url = new URL(config.webhook_url ?? ""); } catch { return "Enter the incoming webhook URL."; }
  if (url.protocol !== "https:" || url.username || (url.port && url.port !== "443")) return "The webhook URL must use https.";
  if (!WEBHOOK_HOSTS[channel](url.hostname.toLowerCase())) {
    return channel === "teams" ? "Use a Teams incoming webhook or Workflows URL (webhook.office.com, logic.azure.com)." : "Use a Slack incoming webhook URL (hooks.slack.com).";
  }
  return null;
}

// ---- the delivery log -------------------------------------------------------------------------------------------

export const STATUS_LABEL: Record<DeliveryStatus, string> = { pending: "Retry queued", sent: "Sent", failed: "Failed", held: "Held", bundled: "In a digest" };
export function statusTone(s: DeliveryStatus): "success" | "danger" | "neutral" | "accent" {
  return s === "sent" ? "success" : s === "failed" ? "danger" : s === "pending" ? "accent" : "neutral";
}

export function logCounts(items: Delivery[]): Record<DeliveryStatus, number> {
  const out: Record<DeliveryStatus, number> = { pending: 0, sent: 0, failed: 0, held: 0, bundled: 0 };
  for (const d of items) out[d.status] += 1;
  return out;
}

export const canRetry = (d: Delivery) => d.status === "failed";

/** "Sent" or "Sent after 3 tries"; a waiting retry says when. */
export function statusText(d: Delivery): string {
  if (d.status === "sent" && d.attempts > 1) return `Sent after ${d.attempts} tries`;
  if (d.status === "pending" && d.attempts > 0) return "Retrying";
  return STATUS_LABEL[d.status];
}

// ---- my modes per channel (brief 204) --------------------------------------------------------------------------

export type Mode = "everything" | "assigned" | "digest" | "off";
export const MODES: Mode[] = ["everything", "assigned", "digest", "off"];
export const MODE_LABEL: Record<Mode, string> = {
  everything: "Everything", assigned: "Only what is assigned to me, and escalations", digest: "Digest only", off: "Off",
};
export const MODE_CHANNELS: DeliveryChannel[] = ["in_app", "email", "sms", "teams", "slack"];
export const DEFAULT_MODES: Record<DeliveryChannel, Mode> = { in_app: "everything", email: "assigned", sms: "off", teams: "off", slack: "off" };
export interface Modes { modes: Record<string, Mode>; phone: string | null; labels?: Record<string, string> }

/** Mistakes the API would refuse, caught while typing. */
export function checkModes(m: Modes): string | null {
  if (m.modes.in_app === "off") return "The in-app inbox is always on.";
  if (m.phone && !/^\+[0-9]{7,15}$/.test(m.phone)) return "Your number looks like +15551234567.";
  if (m.modes.sms && m.modes.sms !== "off" && !m.phone) return "Add your mobile number to get text messages.";
  return null;
}
