"use client";
/**
 * Settings › Notifications › Company channels (brief 109, extended by 204; owners and admins): SMTP for email, Teams
 * and Slack incoming webhooks (one per team if you like), and SMS through a provider. Outbound only: nothing reads
 * replies. Secrets (SMTP password, SMS token) are never stored here: give the name of the environment variable the
 * worker reads. Saved webhook URLs are shown masked.
 *
 * Nothing leaves Racklore until a channel is saved, a test message worked, and you turned it on. The page offers
 * only the next allowed step: Save, then Send a test, then Turn on.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { getSafetySetting, listChannels, removeChannel, saveChannel, setChannelEnabled, setSafetySetting, testChannel } from "./api";
import { CHANNEL_STATE_LABEL, channelState, checkChannel, type ChannelSettings, type ChannelState, type SettingsChannel } from "./logic";

const TITLE: Record<SettingsChannel, string> = { email: "Email (SMTP)", teams: "Microsoft Teams", slack: "Slack", sms: "Text messages (SMS)" };
const HINT: Record<SettingsChannel, string> = {
  email: "Messages to each member's sign-in email, with a link that stops them without logging in.",
  teams: "Posts in the channel the incoming webhook or Workflow belongs to. Add a webhook per team to post in each team's own channel.",
  slack: "Posts in the channel the incoming webhook belongs to.",
  sms: "Text messages to the mobile number each person gave. Title and link only, never details. Off until you turn it on.",
};
const STATE_TONE: Record<ChannelState, "success" | "danger" | "neutral" | "accent"> = {
  on: "success", ready: "accent", needs_test: "accent", test_failed: "danger", not_set_up: "neutral",
};
const WAIT_MS = 4000;
const WAIT_TRIES = 30;

const draftOf = (c: ChannelSettings): Record<string, string> => {
  const cfg = c.config as Record<string, unknown>;
  if (c.channel === "email") return { host: String(cfg.host ?? ""), port: String(cfg.port ?? "587"), sender: String(cfg.sender ?? ""), username: String(cfg.username ?? ""), password_env: String(cfg.password_env ?? "") };
  if (c.channel === "sms") return { account_sid: String(cfg.account_sid ?? ""), from_number: String(cfg.from_number ?? ""), auth_token_env: String(cfg.auth_token_env ?? "") };
  return { webhook_url: "" };
};

function ChannelCard({ c, onSaved }: { c: ChannelSettings; onSaved: (c: ChannelSettings | null) => void }) {
  const cfg = c.config as Record<string, unknown>;
  const [draft, setDraft] = useState<Record<string, string>>(draftOf(c));
  const [error, setError] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [waiting, setWaiting] = useState(false);
  const tries = useRef(0);
  const state = channelState(c);
  const isWebhook = c.channel === "teams" || c.channel === "slack";
  const problem = isWebhook && !draft.webhook_url ? null : checkChannel(c.channel, draft);
  const set = (k: string, v: string) => { setDraft({ ...draft, [k]: v }); setMsg(""); };

  // After "Send a test", ask for the result until the worker has sent it (or we give up after two minutes).
  const sentAt = useRef<string | null>(null);
  useEffect(() => {
    if (!waiting) return;
    const id = setInterval(async () => {
      tries.current += 1;
      try {
        const fresh = (await listChannels()).find((x) => x.channel === c.channel);
        const done = fresh && fresh.last_test && fresh.last_test.at !== sentAt.current;
        if (fresh && (done || tries.current >= WAIT_TRIES)) {
          setWaiting(false);
          setMsg(done ? (fresh.last_test?.ok ? "The test message worked." : "The test message failed.") : "No answer yet. Check again in a moment.");
          onSaved(fresh);
        }
      } catch (e) { setWaiting(false); setError(e); }
    }, WAIT_MS);
    return () => clearInterval(id);
  }, [waiting, c.channel, onSaved]);

  const save = async () => {
    setError(null);
    const body = c.channel === "email"
      ? { host: draft.host.trim(), port: Number(draft.port || 587), sender: draft.sender.trim(), username: draft.username.trim() || null, password_env: draft.password_env.trim() || null, starttls: true }
      : c.channel === "sms"
        ? { provider: "twilio", account_sid: draft.account_sid.trim(), from_number: draft.from_number.trim(), auth_token_env: draft.auth_token_env.trim() }
        : { webhook_url: draft.webhook_url.trim(), ...(cfg.team_webhooks ? { team_webhooks: cfg.team_webhooks } : {}) };
    try { onSaved(await saveChannel(c.channel, body)); setMsg("Saved, turned off. Send a test message next."); if (isWebhook) setDraft({ webhook_url: "" }); }
    catch (e) { setError(e); }
  };
  const test = async () => {
    setError(null); setMsg("Test message queued. It is sent within a minute.");
    sentAt.current = c.last_test?.at ?? null; tries.current = 0;
    try { await testChannel(c.channel); setWaiting(true); } catch (e) { setError(e); setMsg(""); }
  };
  const toggle = async (on: boolean) => {
    setError(null);
    try { onSaved(await setChannelEnabled(c.channel, on)); setMsg(on ? "Turned on." : "Turned off."); } catch (e) { setError(e); }
  };
  const remove = async () => {
    setError(null);
    try { await removeChannel(c.channel); onSaved(null); setMsg("Removed."); } catch (e) { setError(e); }
  };
  const wide = c.channel === "email" || c.channel === "sms";
  return (
    <div className={wide ? "rounded-md border border-line p-3 lg:col-span-2" : "rounded-md border border-line p-3"} data-testid={`channel-${c.channel}`}>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-ink">{TITLE[c.channel]}</h3>
        <Badge tone={STATE_TONE[state]}>{CHANNEL_STATE_LABEL[state]}</Badge>
        {c.last_test && !waiting && (
          <span className={c.last_test.ok ? "text-xs text-ink-muted" : "text-xs text-danger"}>
            {c.last_test.ok ? "Last test worked" : `Last test failed${c.last_test.error ? `: ${c.last_test.error}` : ""}`}
          </span>
        )}
      </div>
      <p className="mb-3 text-xs text-ink-muted">{HINT[c.channel]}</p>
      {error != null && <ErrorNotice error={error} className="mb-3" />}
      {c.channel === "email" ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <Field label="SMTP host"><Input value={draft.host} onChange={(e) => set("host", e.target.value)} placeholder="smtp.plant.example" /></Field>
          <Field label="Port"><Input inputMode="numeric" value={draft.port} onChange={(e) => set("port", e.target.value)} /></Field>
          <Field label="Sender address"><Input type="email" value={draft.sender} onChange={(e) => set("sender", e.target.value)} placeholder="reports@plant.example" /></Field>
          <Field label="User name (optional)"><Input value={draft.username} onChange={(e) => set("username", e.target.value)} /></Field>
          <Field label="Password variable (optional)" hint="The worker reads the password from this environment variable. It is never stored here.">
            <Input value={draft.password_env} onChange={(e) => set("password_env", e.target.value)} placeholder="SMTP_PASSWORD" />
          </Field>
        </div>
      ) : c.channel === "sms" ? (
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Provider account id" hint="Twilio account SID."><Input value={draft.account_sid} onChange={(e) => set("account_sid", e.target.value)} /></Field>
          <Field label="Sending number"><Input value={draft.from_number} onChange={(e) => set("from_number", e.target.value)} placeholder="+15551234567" /></Field>
          <Field label="Token variable" hint="The worker reads the auth token from this environment variable. It is never stored here.">
            <Input value={draft.auth_token_env} onChange={(e) => set("auth_token_env", e.target.value)} placeholder="SMS_AUTH_TOKEN" />
          </Field>
        </div>
      ) : (
        <Field label="Incoming webhook URL" hint={c.configured ? `Saved: ${String(cfg.webhook_url ?? "")}. Paste a new URL to replace it (it will need a new test).` : "Paste the URL from the channel's incoming webhook."}>
          <Input type="url" value={draft.webhook_url} onChange={(e) => set("webhook_url", e.target.value)} placeholder="https://" />
        </Field>
      )}
      {isWebhook && Array.isArray(cfg.team_webhooks) && cfg.team_webhooks.length > 0 && (
        <p className="mt-2 text-xs text-ink-muted">{cfg.team_webhooks.length} team {cfg.team_webhooks.length === 1 ? "webhook" : "webhooks"} saved.</p>
      )}
      {problem && <p className="mt-2 text-xs text-danger">{problem}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button variant="primary" size="md" onClick={() => void save()} disabled={!!problem || (isWebhook && !draft.webhook_url)}>Save {TITLE[c.channel]}</Button>
        {c.configured && <Button size="md" onClick={() => void test()} disabled={waiting}>{waiting ? "Waiting for the test…" : "Send a test message"}</Button>}
        {state === "ready" && <Button size="md" variant="primary" onClick={() => void toggle(true)}>Turn on</Button>}
        {state === "on" && <Button size="md" onClick={() => void toggle(false)}>Turn off</Button>}
        {c.configured && <Button variant="ghost" onClick={() => void remove()}>Remove</Button>}
        <span role="status" className="text-sm text-ink-muted">{msg}</span>
      </div>
    </div>
  );
}

function SafetySetting() {
  const [on, setOn] = useState<boolean | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => { getSafetySetting().then(setOn, setError); }, []);
  const flip = useCallback(async (v: boolean) => {
    setError(null);
    try { setOn(await setSafetySetting(v)); } catch (e) { setError(e); }
  }, []);
  return (
    <div className="rounded-md border border-line p-3 lg:col-span-2">
      <label className="flex items-start gap-3 text-sm text-ink">
        <input type="checkbox" className="mt-1 h-4 w-4" checked={!!on} disabled={on === null} onChange={(e) => void flip(e.target.checked)} />
        <span>
          <span className="font-medium">Urgent safety items ignore quiet hours</span>
          <span className="block text-xs text-ink-muted">Off by default. When on, an urgent safety item reaches people by email and text even during their quiet hours. Everything else still waits.</span>
        </span>
      </label>
      {error != null && <ErrorNotice error={error} className="mt-2" />}
    </div>
  );
}

export function ChannelsPanel({ channels, error, onChange }: {
  channels: ChannelSettings[] | null; error: unknown; onChange: (c: ChannelSettings) => void;
}) {
  return (
    <Card>
      <CardHeader title="Company channels" subtitle="Owners and admins. Outbound only. Nothing is sent until a channel is saved, a test message works and you turn it on." />
      <div className="grid gap-3 p-4 lg:grid-cols-2">
        {error != null ? <div className="lg:col-span-2"><ErrorNotice error={error} /></div>
          : !channels ? <div className="lg:col-span-2"><SkeletonRows rows={3} label="Loading channels" /></div>
          : (
            <>
              {channels.map((c) => (
                <ChannelCard key={`${c.channel}-${c.updated_at ?? "new"}-${c.tested_at ?? ""}`} c={c}
                  onSaved={(saved) => onChange(saved ?? { channel: c.channel, enabled: false, configured: false, config: {}, updated_at: null, tested_at: null, last_test: null, live: false })} />
              ))}
              <SafetySetting />
            </>
          )}
      </div>
    </Card>
  );
}
