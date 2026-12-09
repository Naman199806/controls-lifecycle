"use client";
/** "Where techs work" setup (brief 117): panel links for CMMS side panels / Teams tabs / HMI browsers, and the
 *  Teams and Slack bot's channel -> line mapping. Needs a login. Nothing here writes into a CMMS or chat tool:
 *  the engineer pastes the link there, using that tool's own documented way to show a URL. */
import { useState } from "react";
import { CopyOnce } from "@/components/ui/copy-once";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import {
  createChatInstall, createEmbedToken, isMockMode, listChatInstalls, listChatLog, listEmbedTokens, mapChatChannel,
  revokeEmbedToken, setChatInstallStatus, unmapChatChannel,
} from "./api";
import { GUIDES, parseOrigins } from "./logic";
import type { ChatInstall, EmbedTokenCreated } from "./types";

const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "never");

function TokenSection({ scope0, target0 }: { scope0: "machine" | "line"; target0: string }) {
  const [scope, setScope] = useState<"machine" | "line">(scope0);
  const [target, setTarget] = useState(target0);
  const [origins, setOrigins] = useState("");
  const [label, setLabel] = useState("");
  const [days, setDays] = useState(365);
  const [made, setMade] = useState<EmbedTokenCreated | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const q = scope === "machine" ? { machine_id: target || undefined } : { line_id: target || undefined };
  const list = useLoad(() => listEmbedTokens(q), [scope, target, made?.id]);
  const parsed = parseOrigins(origins);

  async function create() {
    setBusy(true); setErr(null);
    try {
      setMade(await createEmbedToken({ scope, target_id: target.trim(), allowed_origins: parsed.origins, label: label.trim() || null, expires_in_days: days }));
    } catch (e) { setErr(e); } finally { setBusy(false); }
  }

  async function revoke(id: string) {
    try { await revokeEmbedToken(id); list.reload(); } catch (e) { setErr(e); }
  }

  const base = typeof window !== "undefined" ? window.location.origin : "";
  return (
    <Card>
      <CardHeader title="Panel links" subtitle="A view-only Racklore panel for one machine or line, shown inside your CMMS, a Teams tab or an HMI browser. Revoke a link at any time." />
      <div className="grid gap-3 px-4 py-3 md:grid-cols-2">
        <Field label="Show">
          <Select value={scope} onChange={(e) => setScope(e.target.value as "machine" | "line")}>
            <option value="machine">One machine</option>
            <option value="line">A whole line</option>
          </Select>
        </Field>
        <Field label={scope === "machine" ? "Machine id" : "Line id"} hint="From the machine or line page in Racklore.">
          <Input value={target} onChange={(e) => setTarget(e.target.value)} className="font-mono" />
        </Field>
        <Field label="Sites that may show it" hint="One https address per line, e.g. https://yourplant.maintainx.com or https://teams.microsoft.com. Leave empty to open it only on its own (QR on a tablet).">
          <textarea value={origins} onChange={(e) => setOrigins(e.target.value)} rows={3} aria-invalid={parsed.bad.length > 0}
            className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 font-mono text-xs text-ink focus:border-accent focus:outline-none aria-invalid:border-danger" />
          {parsed.bad.length > 0 && <span className="mt-1 block text-xs text-danger">Not an https address: {parsed.bad.join(", ")}</span>}
        </Field>
        <div className="grid gap-3">
          <Field label="Where it is used"><Input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="MaintainX asset tab" /></Field>
          <Field label="Expires after (days)"><Input type="number" min={1} max={730} value={days} onChange={(e) => setDays(Number(e.target.value) || 365)} /></Field>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-3">
        <Button variant="primary" disabled={busy || !target.trim() || parsed.bad.length > 0} onClick={create}>Create panel link</Button>
        {isMockMode() && <Badge tone="info">Sample data</Badge>}
      </div>
      {err ? <div className="px-4 pb-3"><ErrorNotice error={err} /></div> : null}
      {made && (
        <div className="px-4 pb-3">
          <CopyOnce label="Panel link (paste it into the CMMS or Teams tab)" value={`${base}${made.embed_url}`}
            warning="Shown once. Anyone with this link can view this panel until you revoke it." onDone={() => setMade(null)} />
        </div>
      )}
      <div className="border-t border-line px-4 py-3">
        <h3 className="mb-2 text-sm font-semibold text-ink">Links for this {scope}</h3>
        {list.error ? <ErrorNotice error={list.error} /> : !list.data ? <Skeleton className="h-16 w-full" /> : list.data.length === 0 ? (
          <EmptyState title="No panel links yet" body="Create one above, then paste it where your techs already look." />
        ) : (
          <ul className="divide-y divide-line">
            {list.data.map((t) => (
              <li key={t.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span className="min-w-0">
                  <span className="block text-sm text-ink">{t.label ?? "Panel link"} <span className="font-mono text-xs text-ink-muted">{t.prefix}…</span></span>
                  <span className="block text-xs text-ink-muted">
                    {t.allowed_origins.length ? t.allowed_origins.join(", ") : "Opens on its own only"} · last used {day(t.last_used_at)} · expires {day(t.expires_at)}
                  </span>
                </span>
                {t.revoked ? <Badge tone="danger">Revoked</Badge> : <Button size="sm" variant="danger" onClick={() => revoke(t.id)}>Revoke</Button>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function InstallCard({ inst, onChange }: { inst: ChatInstall; onChange: () => void }) {
  const [channel, setChannel] = useState("");
  const [line, setLine] = useState("");
  const [name, setName] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function run(fn: () => Promise<unknown>) {
    setErr(null);
    try { await fn(); onChange(); } catch (e) { setErr(e); }
  }
  return (
    <li className="space-y-2 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-medium text-ink">
          {inst.platform === "slack" ? "Slack" : "Microsoft Teams"} · {inst.workspace_name ?? inst.workspace_id}{" "}
          <Badge tone={inst.status === "active" ? "success" : "neutral"}>{inst.status === "active" ? "Answering" : "Off"}</Badge>
        </span>
        <Button size="sm" onClick={() => run(() => setChatInstallStatus(inst.id, inst.status === "active" ? "disabled" : "active"))}>
          {inst.status === "active" ? "Turn off" : "Turn on"}
        </Button>
      </div>
      {inst.channels.length === 0 ? <p className="text-xs text-ink-muted">No channels linked yet: the bot answers only in linked channels.</p> : (
        <ul className="space-y-1">
          {inst.channels.map((c) => (
            <li key={c.channel_id} className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink">
              <span>{c.name ?? c.channel_id} <span className="font-mono text-ink-muted">→ line {c.line_id}</span></span>
              <button type="button" className="text-ink-muted underline hover:text-ink" onClick={() => run(() => unmapChatChannel(inst.id, c.channel_id))}>Unlink</button>
            </li>
          ))}
        </ul>
      )}
      <div className="grid gap-2 md:grid-cols-4">
        <Input aria-label="Channel id" placeholder={inst.platform === "slack" ? "Channel id (C0...)" : "Channel id (19:...@thread.tacv2)"} value={channel} onChange={(e) => setChannel(e.target.value)} className="font-mono" />
        <Input aria-label="Channel name" placeholder="#line-4" value={name} onChange={(e) => setName(e.target.value)} />
        <Input aria-label="Line id" placeholder="Line id" value={line} onChange={(e) => setLine(e.target.value)} className="font-mono" />
        <Button disabled={!channel.trim() || !line.trim()} onClick={() => run(() => mapChatChannel(inst.id, { channel_id: channel.trim(), line_id: line.trim(), name: name.trim() || null }))}>Link channel</Button>
      </div>
      {err ? <ErrorNotice error={err} /> : null}
    </li>
  );
}

function ChatSection() {
  const installs = useLoad(listChatInstalls, []);
  const log = useLoad(listChatLog, []);
  const [platform, setPlatform] = useState<"slack" | "teams">("slack");
  const [ws, setWs] = useState("");
  const [wsName, setWsName] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function add() {
    setErr(null);
    try { await createChatInstall({ platform, workspace_id: ws.trim(), workspace_name: wsName.trim() || null }); setWs(""); setWsName(""); installs.reload(); } catch (e) { setErr(e); }
  }
  return (
    <Card>
      <CardHeader title="Teams and Slack" subtitle="Techs type “F214 on robot 4” in the line's channel; Racklore replies in the thread with the cited fix, the spare on the shelf and a link. It answers only when @mentioned and posts only replies." />
      <div className="px-4 py-3">
        {installs.error ? <ErrorNotice error={installs.error} /> : !installs.data ? <Skeleton className="h-20 w-full" /> : installs.data.length === 0 ? (
          <EmptyState title="No workspace connected" body="Install the Racklore app in Teams or Slack (see the setup guide), then connect the workspace here." />
        ) : (
          <ul className="divide-y divide-line">{installs.data.map((i) => <InstallCard key={i.id} inst={i} onChange={installs.reload} />)}</ul>
        )}
      </div>
      <div className="grid gap-2 border-t border-line px-4 py-3 md:grid-cols-4">
        <Select aria-label="Platform" value={platform} onChange={(e) => setPlatform(e.target.value as "slack" | "teams")}>
          <option value="slack">Slack</option>
          <option value="teams">Microsoft Teams</option>
        </Select>
        <Input aria-label="Workspace id" placeholder={platform === "slack" ? "Slack team id (T0...)" : "Microsoft tenant id"} value={ws} onChange={(e) => setWs(e.target.value)} className="font-mono" />
        <Input aria-label="Workspace name" placeholder="Plant 2" value={wsName} onChange={(e) => setWsName(e.target.value)} />
        <Button variant="primary" disabled={!ws.trim()} onClick={add}>Connect workspace</Button>
      </div>
      {err ? <div className="px-4 pb-3"><ErrorNotice error={err} /></div> : null}
      <div className="border-t border-line px-4 py-3">
        <h3 className="mb-2 text-sm font-semibold text-ink">Recent questions</h3>
        {!log.data ? <Skeleton className="h-12 w-full" /> : log.data.length === 0 ? <p className="text-sm text-ink-muted">Nothing asked yet.</p> : (
          <ul className="divide-y divide-line">
            {log.data.map((x) => (
              <li key={x.id} className="py-2 text-sm">
                <p className="text-ink">{x.question}</p>
                <p className="text-xs text-ink-muted">{x.asked_by ?? "Someone"} · {x.status.replace("_", " ")}{x.answer.citations?.length ? ` · ${x.answer.citations.length} source${x.answer.citations.length > 1 ? "s" : ""}` : ""}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

export function EmbedSetup({ scope, target }: { scope: "machine" | "line"; target: string }) {
  return (
    <div className="mx-auto max-w-[1100px] space-y-4 p-4">
      <PageHeader title="Where techs work" description="Show Racklore inside the tools techs already open: the CMMS work order, a Teams tab, the line's chat channel, the machine's QR label. Read only: Racklore never writes into them." />
      <TokenSection scope0={scope} target0={target} />
      <ChatSection />
      <Card>
        <CardHeader title="Setup guides" subtitle="Each tool's own documented way to show a link or a web panel. In the repository under docs/where-techs-work/." />
        <ul className="grid gap-x-4 gap-y-1 px-4 py-3 text-sm sm:grid-cols-2">
          {GUIDES.map((g) => <li key={g.key}><span className="font-medium text-ink">{g.name}</span> <span className="text-ink-muted">· {g.how}</span></li>)}
        </ul>
      </Card>
    </div>
  );
}
