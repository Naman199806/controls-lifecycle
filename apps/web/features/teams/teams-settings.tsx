"use client";
/**
 * Routing and settings (brief 200): teams, the fixed routing rules, who owns each machine per shift, the escalation window,
 * notification channels, people who are off today, the shift board link and digests. Admins edit; everyone else reads.
 */
import { useState, type ReactNode } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { Badge, Button, Card, CardHeader, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { Loading } from "@/components/ui/states";
import { checkRemoveTeam, checkRule } from "../action-routing/rules";
import type { RoutingConfig, RoutingRule, Team } from "../action-routing/types";
import { KIND_LABEL } from "../tickets/logic";
import { ME, usePlaces, useTickets, useToday } from "../tickets/store";
import { TICKET_KINDS, type TicketKind } from "../tickets/types";
import { useAccessLinks } from "./access-store";
import { useRoutingConfig } from "./config-store";
import { boardPath, CHANNEL_LABEL, channelState, digestFor, type Channel } from "./logic";
import { qrSvg } from "./qr";
import { useIsAdmin } from "./use-admin";

type Update = (fn: (c: RoutingConfig) => RoutingConfig) => void;
const uid = () => crypto.randomUUID();

function Err({ msg }: { msg: string }) { return msg ? <p role="alert" className="px-4 pb-3 text-sm text-danger">{msg}</p> : null; }
function Box({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return <Card aria-label={title}><CardHeader title={title} subtitle={subtitle} />{children}</Card>;
}

function TeamsBox({ cfg, update, admin }: { cfg: RoutingConfig; update: Update; admin: boolean }) {
  const [name, setName] = useState("");
  const [err, setErr] = useState("");
  const patch = (id: string, f: (t: Team) => Team) => update((c) => ({ ...c, teams: c.teams.map((t) => (t.id === id ? f(t) : t)) }));
  return (
    <Box title="Teams" subtitle="Rename, add or remove. A person has one role and can be on several teams.">
      <ul className="divide-y divide-line">
        {cfg.teams.map((t) => (
          <li key={t.id} className="space-y-2 px-4 py-3">
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Name"><Input aria-label={`Name of ${t.name}`} defaultValue={t.name} disabled={!admin} className="w-44" onBlur={(e) => { const v = e.target.value.trim(); if (v && v !== t.name) patch(t.id, (x) => ({ ...x, name: v })); }} /></Field>
              <Field label="Lead"><Select aria-label={`Lead of ${t.name}`} disabled={!admin} value={t.lead_id ?? ""} onChange={(e) => patch(t.id, (x) => ({ ...x, lead_id: e.target.value || null }))} className="w-44"><option value="">No lead</option>{cfg.people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
              {admin && <Button variant="danger" size="sm" onClick={() => { const m = checkRemoveTeam(t.id, cfg.rules); if (m) { setErr(m); return; } setErr(""); update((c) => ({ ...c, teams: c.teams.filter((x) => x.id !== t.id), owners: c.owners.filter((o) => o.team_id !== t.id) })); }}>Remove</Button>}
            </div>
            <fieldset className="flex flex-wrap gap-x-4 gap-y-1"><legend className="text-xs text-ink-muted">Members</legend>
              {cfg.people.map((p) => (
                <label key={p.id} className="inline-flex items-center gap-1.5 text-sm"><input type="checkbox" disabled={!admin} checked={t.member_ids.includes(p.id)}
                  onChange={(e) => patch(t.id, (x) => ({ ...x, member_ids: e.target.checked ? [...new Set([...x.member_ids, p.id])] : x.member_ids.filter((m) => m !== p.id) }))} />{p.name}</label>
              ))}
            </fieldset>
          </li>
        ))}
      </ul>
      {admin && (
        <form className="flex flex-wrap items-end gap-2 border-t border-line px-4 py-3" onSubmit={(e) => { e.preventDefault(); const v = name.trim(); if (!v) { setErr("Give the team a name."); return; } if (cfg.teams.some((t) => t.name.toLowerCase() === v.toLowerCase())) { setErr("There is already a team with that name."); return; } setErr(""); update((c) => ({ ...c, teams: [...c.teams, { id: `t-${uid().slice(0, 8)}`, name: v, lead_id: null, member_ids: [] }] })); setName(""); }}>
          <Field label="New team"><Input aria-label="New team name" value={name} onChange={(e) => setName(e.target.value)} className="w-48" /></Field><Button type="submit" variant="primary">Add team</Button>
        </form>
      )}
      <Err msg={err} />
    </Box>
  );
}

function RulesBox({ cfg, update, admin }: { cfg: RoutingConfig; update: Update; admin: boolean }) {
  const [label, setLabel] = useState("");
  const [patterns, setPatterns] = useState("");
  const [kind, setKind] = useState<TicketKind | "">("");
  const [team, setTeam] = useState("");
  const [err, setErr] = useState("");
  const move = (i: number, d: -1 | 1) => update((c) => { const r = [...c.rules]; const j = i + d; if (j < 0 || j >= r.length) return c; [r[i], r[j]] = [r[j], r[i]]; return { ...c, rules: r }; });
  const teamName = (id: string) => cfg.teams.find((t) => t.id === id)?.name ?? "removed team";
  return (
    <Box title="Routing rules" subtitle="The first rule that matches decides the team. Fault codes end in * to match a family: F-4* matches F-401.">
      <ol className="divide-y divide-line">
        {cfg.rules.map((r, i) => (
          <li key={r.id} className="flex flex-wrap items-center gap-2 px-4 py-2 text-sm" data-testid="rule">
            <span className="w-6 text-ink-muted">{i + 1}.</span>
            <span className="font-medium">{r.label}</span>
            <span className="text-ink-muted">{[...r.kinds.map((k) => KIND_LABEL[k]), ...r.fault_patterns].join(", ")}</span>
            <span>→ <Badge>{teamName(r.team_id)}</Badge></span>
            <span className="text-xs text-ink-muted">{r.source}</span>
            {admin && <span className="ml-auto flex gap-1"><Button size="sm" variant="ghost" aria-label={`Move ${r.label} up`} disabled={i === 0} onClick={() => move(i, -1)}>Up</Button><Button size="sm" variant="ghost" aria-label={`Move ${r.label} down`} disabled={i === cfg.rules.length - 1} onClick={() => move(i, 1)}>Down</Button><Button size="sm" variant="ghost" aria-label={`Remove rule ${r.label}`} onClick={() => update((c) => ({ ...c, rules: c.rules.filter((x) => x.id !== r.id) }))}>Remove</Button></span>}
          </li>
        ))}
      </ol>
      {admin && (
        <form aria-label="Add a rule" className="flex flex-wrap items-end gap-2 border-t border-line px-4 py-3" onSubmit={(e) => {
          e.preventDefault();
          const rule: RoutingRule = { id: `r-${uid().slice(0, 8)}`, label: label.trim(), kinds: kind ? [kind] : [], fault_patterns: patterns.split(",").map((p) => p.trim()).filter(Boolean), team_id: team, source: "Added by an admin" };
          const m = checkRule(rule, cfg.teams);
          if (m) { setErr(m); return; }
          setErr(""); update((c) => ({ ...c, rules: [rule, ...c.rules] })); setLabel(""); setPatterns(""); setKind(""); setTeam("");
        }}>
          <Field label="Rule name"><Input aria-label="Rule name" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="servo fault F-4xx" className="w-48" /></Field>
          <Field label="Kind (optional)"><Select aria-label="Rule kind" value={kind} onChange={(e) => setKind(e.target.value as TicketKind | "")} className="w-40"><option value="">Any kind</option>{TICKET_KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}</Select></Field>
          <Field label="Fault codes (comma separated)"><Input aria-label="Rule fault codes" value={patterns} onChange={(e) => setPatterns(e.target.value)} placeholder="F-4*, SERVO*" className="w-52" /></Field>
          <Field label="Sends to"><Select aria-label="Rule team" value={team} onChange={(e) => setTeam(e.target.value)} className="w-40"><option value="">Pick a team</option>{cfg.teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select></Field>
          <Button type="submit" variant="primary">Add rule (goes first)</Button>
        </form>
      )}
      <Err msg={err} />
    </Box>
  );
}

function OwnersBox({ cfg, update, admin }: { cfg: RoutingConfig; update: Update; admin: boolean }) {
  const places = usePlaces();
  const [machine, setMachine] = useState("");
  const [team, setTeam] = useState("");
  const [shift, setShift] = useState("*");
  const [owner, setOwner] = useState("");
  const [backup, setBackup] = useState("");
  const [err, setErr] = useState("");
  const machineName = (id: string) => places.data?.find((p) => p.machine_id === id)?.machine ?? id;
  const person = (id: string | null) => cfg.people.find((p) => p.id === id)?.name ?? "nobody";
  const machines = places.data ?? [];
  return (
    <Box title="Who owns what" subtitle="Inside a team: the owner of the machine on the current shift, then the backup, then the team lead.">
      <ul className="divide-y divide-line" aria-label="Machine owners">
        {cfg.owners.map((o, i) => (
          <li key={`${o.machine_id}-${o.team_id}-${o.shift_id}-${i}`} className="flex flex-wrap items-center gap-2 px-4 py-2 text-sm">
            <span className="font-medium">{machineName(o.machine_id)}</span><Badge>{cfg.teams.find((t) => t.id === o.team_id)?.name ?? "removed team"}</Badge>
            <span className="text-ink-muted">{o.shift_id === "*" ? "every shift" : cfg.shifts.find((s) => s.id === o.shift_id)?.label ?? o.shift_id}</span>
            <span>owner {person(o.owner_id)} · backup {person(o.backup_id)}</span>
            {admin && <Button size="sm" variant="ghost" className="ml-auto" aria-label={`Remove owner of ${machineName(o.machine_id)}`} onClick={() => update((c) => ({ ...c, owners: c.owners.filter((_, j) => j !== i) }))}>Remove</Button>}
          </li>
        ))}
        {!cfg.owners.length && <li className="px-4 py-3 text-sm text-ink-muted">No machine owners yet. Until you add them, items go to the team lead.</li>}
      </ul>
      {admin && (
        <form aria-label="Set a machine owner" className="flex flex-wrap items-end gap-2 border-t border-line px-4 py-3" onSubmit={(e) => {
          e.preventDefault();
          if (!machine || !team) { setErr("Pick the machine and the team."); return; }
          setErr("");
          update((c) => ({ ...c, owners: [...c.owners.filter((o) => !(o.machine_id === machine && o.team_id === team && o.shift_id === shift)), { machine_id: machine, team_id: team, shift_id: shift, owner_id: owner || null, backup_id: backup || null }] }));
        }}>
          <Field label="Machine"><Select aria-label="Owner machine" value={machine} onChange={(e) => setMachine(e.target.value)} className="w-48"><option value="">Pick a machine</option>{machines.map((m) => <option key={m.machine_id} value={m.machine_id}>{m.machine} ({m.line})</option>)}</Select></Field>
          <Field label="Team"><Select aria-label="Owner team" value={team} onChange={(e) => setTeam(e.target.value)} className="w-36"><option value="">Pick a team</option>{cfg.teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select></Field>
          <Field label="Shift"><Select aria-label="Owner shift" value={shift} onChange={(e) => setShift(e.target.value)} className="w-36"><option value="*">Every shift</option>{cfg.shifts.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}</Select></Field>
          <Field label="Owner"><Select aria-label="Machine owner" value={owner} onChange={(e) => setOwner(e.target.value)} className="w-40"><option value="">Nobody</option>{cfg.people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
          <Field label="Backup"><Select aria-label="Machine backup" value={backup} onChange={(e) => setBackup(e.target.value)} className="w-40"><option value="">Nobody</option>{cfg.people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
          <Button type="submit" variant="primary">Save owner</Button>
        </form>
      )}
      <Err msg={err} />
    </Box>
  );
}

function DeliveryBox({ cfg, update, admin }: { cfg: RoutingConfig; update: Update; admin: boolean }) {
  const demo = true; // Email, text and chat are a preview in this build: nothing is sent until the API has a configured channel.
  const { tickets } = useTickets();
  const today = useToday();
  const [team, setTeam] = useState(cfg.teams[0]?.id ?? "");
  const t = cfg.teams.find((x) => x.id === team) ?? cfg.teams[0];
  const digest = t ? digestFor(tickets, t, cfg.teams, today, "this shift") : null;
  const channels: Channel[] = ["email", "sms", "chat"];
  const key = { email: "email", sms: "sms", chat: "chat" } as const;
  return (
    <Box title="Escalation and messages" subtitle="In the app always. Email, text and Teams or Slack are a preview until a channel is configured; the demo never sends.">
      <div className="space-y-3 px-4 py-3">
        <Field label="High or urgent items not accepted after (minutes)" hint="Then backup, then the lead, then the line owner.">
          <Input aria-label="Escalation minutes" type="number" min={5} max={480} disabled={!admin} value={cfg.settings.escalation_minutes} className="w-28"
            onChange={(e) => { const v = Math.round(Number(e.target.value)); if (v >= 5 && v <= 480) update((c) => ({ ...c, settings: { ...c.settings, escalation_minutes: v } })); }} />
        </Field>
        <fieldset className="space-y-1"><legend className="text-xs text-ink-muted">Channels</legend>
          <p className="text-sm">{CHANNEL_LABEL.in_app}: always on.</p>
          {channels.map((ch) => (
            <label key={ch} className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={!admin} checked={cfg.settings.channels[key[ch as "email"]]} onChange={(e) => update((c) => ({ ...c, settings: { ...c.settings, channels: { ...c.settings.channels, [key[ch as "email"]]: e.target.checked } } }))} />
              {CHANNEL_LABEL[ch]} <Badge>{channelState(ch, cfg.settings, {}, demo) === "off" ? "off" : "preview only"}</Badge></label>
          ))}
        </fieldset>
        <fieldset className="space-y-1"><legend className="text-xs text-ink-muted">Off today (routing skips them)</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-1">{cfg.people.map((p) => <label key={p.id} className="inline-flex items-center gap-1.5 text-sm"><input type="checkbox" disabled={!admin} checked={cfg.unavailable.includes(p.id)} onChange={(e) => update((c) => ({ ...c, unavailable: e.target.checked ? [...c.unavailable, p.id] : c.unavailable.filter((x) => x !== p.id) }))} />{p.name}</label>)}</div>
        </fieldset>
        <section aria-label="Digest preview" className="space-y-2">
          <div className="flex flex-wrap items-end gap-2"><Field label="Digest for"><Select aria-label="Digest team" value={team} onChange={(e) => setTeam(e.target.value)} className="w-44">{cfg.teams.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select></Field><Badge>Preview: not sent</Badge></div>
          {digest && <pre className="whitespace-pre-wrap rounded-md bg-surface-sunken px-3 py-2 text-xs text-ink" data-testid="digest">{digest.subject}{"\n"}{digest.lines.join("\n")}</pre>}
        </section>
      </div>
    </Box>
  );
}

function BoardBox({ admin }: { admin: boolean }) {
  const access = useAccessLinks();
  const [fresh, setFresh] = useState("");
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  const url = fresh || (access.board ? `${origin}${boardPath(access.board.token)}` : "");
  return (
    <Box title="Shift board" subtitle="A read-only screen for a TV or kiosk. No login on the screen: the address carries a token. Revoke it and the screen stops.">
      <div className="space-y-2 px-4 py-3">
        {access.board ? <p className="text-sm">A board link is live. <Badge tone="success">Live</Badge></p> : <p className="text-sm text-ink-muted">No board link yet.</p>}
        {admin && <div className="flex flex-wrap gap-2">
          <Button variant="primary" onClick={async () => { const l = await access.createBoard(ME.id); setFresh(`${origin}${boardPath(l.token)}`); }}>{access.board ? "Make a new link (switches the old one off)" : "Create board link"}</Button>
          {access.board && <Button variant="danger" onClick={() => { access.revoke(access.board!.token); setFresh(""); }}>Revoke</Button>}
        </div>}
        {url && access.board && <><p data-testid="board-url" className="break-all rounded-md bg-surface-sunken px-3 py-2 font-mono text-xs">{url}</p>
          <div data-testid="board-qr" className="inline-block rounded-lg border border-line bg-white p-2" dangerouslySetInnerHTML={{ __html: qrSvg(url, "QR code for the shift board", 4) }} /></>}
      </div>
    </Box>
  );
}

export function TeamsSettings() {
  const { cfg, ready, update, error } = useRoutingConfig();
  const admin = useIsAdmin();
  if (!ready) return <Loading label="Loading settings…" />;
  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <Breadcrumbs items={[{ label: "Tickets", href: "/tickets" }, { label: "Teams", href: "/tickets/teams" }, { label: "Routing and settings" }]} />
      <PageHeader title="Routing and settings" description={admin ? "Teams, who owns what, the routing rules, escalation and the shift board." : "Only owners and admins can change these. You can read them."} />
      {error && <p role="alert" className="rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-ink">{error}</p>}
      <TeamsBox cfg={cfg} update={update} admin={admin} />
      <RulesBox cfg={cfg} update={update} admin={admin} />
      <OwnersBox cfg={cfg} update={update} admin={admin} />
      <DeliveryBox cfg={cfg} update={update} admin={admin} />
      <BoardBox admin={admin} />
    </div>
  );
}
