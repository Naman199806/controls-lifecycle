"use client";
/**
 * Settings › Notifications › Company channels (brief 109, owners and admins): SMTP for email, and Microsoft Teams /
 * Slack incoming webhooks. Outbound only: nothing reads replies. The SMTP password is never stored: give the name
 * of the environment variable the worker reads it from. Saved webhook URLs are shown masked.
 */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { removeChannel, saveChannel } from "./api";
import { checkChannel, type ChannelSettings, type SettingsChannel } from "./logic";

const TITLE: Record<SettingsChannel, string> = { email: "Email (SMTP)", teams: "Microsoft Teams", slack: "Slack" };
const HINT: Record<SettingsChannel, string> = {
  email: "Reports and alerts to each member's sign-in email.",
  teams: "One post per report in the channel the incoming webhook or Workflow belongs to.",
  slack: "One post per report in the channel the incoming webhook belongs to.",
};

function ChannelCard({ c, onSaved }: { c: ChannelSettings; onSaved: (c: ChannelSettings | null) => void }) {
  const cfg = c.config as Record<string, unknown>;
  const [draft, setDraft] = useState<Record<string, string>>(c.channel === "email"
    ? { host: String(cfg.host ?? ""), port: String(cfg.port ?? "587"), sender: String(cfg.sender ?? ""), username: String(cfg.username ?? ""), password_env: String(cfg.password_env ?? "") }
    : { webhook_url: "" });
  const [error, setError] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const problem = c.channel === "email" || draft.webhook_url ? checkChannel(c.channel, draft) : null;
  const set = (k: string, v: string) => { setDraft({ ...draft, [k]: v }); setMsg(""); };
  const save = async () => {
    setError(null);
    const body = c.channel === "email"
      ? { host: draft.host.trim(), port: Number(draft.port || 587), sender: draft.sender.trim(), username: draft.username.trim() || null, password_env: draft.password_env.trim() || null, starttls: true }
      : { webhook_url: draft.webhook_url.trim() };
    try { onSaved(await saveChannel(c.channel, body)); setMsg("Saved."); if (c.channel !== "email") setDraft({ webhook_url: "" }); }
    catch (e) { setError(e); }
  };
  const remove = async () => {
    setError(null);
    try { await removeChannel(c.channel); onSaved(null); setMsg("Removed."); } catch (e) { setError(e); }
  };
  return (
    <div className={c.channel === "email" ? "rounded-md border border-line p-3 lg:col-span-2" : "rounded-md border border-line p-3"}>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-ink">{TITLE[c.channel]}</h3>
        {c.configured ? <Badge tone={c.enabled ? "success" : "neutral"}>{c.enabled ? "Set up" : "Off"}</Badge> : <Badge>Not set up</Badge>}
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
      ) : (
        <Field label="Incoming webhook URL" hint={c.configured ? `Saved: ${String(cfg.webhook_url ?? "")}. Paste a new URL to replace it.` : "Paste the URL from the channel's incoming webhook."}>
          <Input type="url" value={draft.webhook_url} onChange={(e) => set("webhook_url", e.target.value)} placeholder="https://" />
        </Field>
      )}
      {problem && <p className="mt-2 text-xs text-danger">{problem}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button variant="primary" size="md" onClick={() => void save()} disabled={!!problem || (c.channel !== "email" && !draft.webhook_url)}>Save {TITLE[c.channel]}</Button>
        {c.configured && <Button variant="ghost" onClick={() => void remove()}>Remove</Button>}
        <span role="status" className="text-sm text-ink-muted">{msg}</span>
      </div>
    </div>
  );
}

export function ChannelsPanel({ channels, error, onChange }: {
  channels: ChannelSettings[] | null; error: unknown; onChange: (c: ChannelSettings) => void;
}) {
  return (
    <Card>
      <CardHeader title="Company channels" subtitle="Owners and admins. Outbound only: nothing is read back from email, Teams or Slack." />
      <div className="grid gap-3 p-4 lg:grid-cols-2">
        {error != null ? <div className="lg:col-span-2"><ErrorNotice error={error} /></div>
          : !channels ? <div className="lg:col-span-2"><SkeletonRows rows={3} label="Loading channels" /></div>
          : channels.map((c) => (
            <ChannelCard key={`${c.channel}-${c.updated_at ?? "new"}`} c={c}
              onSaved={(saved) => onChange(saved ?? { channel: c.channel, enabled: false, configured: false, config: {}, updated_at: null })} />
          ))}
      </div>
    </Card>
  );
}
