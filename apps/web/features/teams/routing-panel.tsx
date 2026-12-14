"use client";
/**
 * Routing on the ticket page (brief 200): why it landed here, Accept / Hand back, hand-offs to another team with required
 * sign-offs, a CMMS ticket number (a note only: Racklore never writes to your CMMS), and a guest link for an outside tech.
 * Added to the ticket page without changing its layout.
 */
import { useState } from "react";
import { Badge, Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { isMember } from "../action-routing/actions";
import { TEAM_IDS } from "../action-routing/rules";
import { ME, useTickets, useViewer } from "../tickets/store";
import type { Ticket } from "../tickets/types";
import { useAccessLinks } from "./access-store";
import { useRoutingConfig } from "./config-store";
import { canShareWithGuest, cmmsRef, GUEST_DAYS, guestPath, queueState } from "./logic";
import { ItemActions } from "./queue-item";
import { useIsAdmin } from "./use-admin";
import { useRoutingActions } from "./use-routing";

export function RoutingPanel({ t }: { t: Ticket }) {
  const { cfg } = useRoutingConfig();
  const actions = useRoutingActions();
  const admin = useIsAdmin();
  const { act } = useTickets();
  const viewer = useViewer();
  const access = useAccessLinks();
  const [to, setTo] = useState("");
  const [mode, setMode] = useState<"signoff" | "send">("signoff");
  const [label, setLabel] = useState("");
  const [note, setNote] = useState("");
  const [cmms, setCmms] = useState("");
  const [days, setDays] = useState<number>(3);
  const [who, setWho] = useState("");
  const [fresh, setFresh] = useState("");
  const [error, setError] = useState("");
  const r = t.routing;
  if (!r) return null;
  const closed = t.status === "done" || t.status === "verified";
  const guests = access.links.filter((l) => l.kind === "guest" && l.ticket_id === t.id && !l.revoked_at);
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  const state = queueState(t);
  const others = cfg.teams.filter((x) => x.id !== r.team_id);

  return (
    <Card aria-label="Routing" data-testid="routing-panel">
      <CardHeader title="Routing" subtitle="Fixed rules an admin can edit. No AI decides this." actions={<Badge tone={state === "unassigned" ? "accent" : "neutral"}>{r.team_name}</Badge>} />
      <div className="space-y-4 px-4 py-3">
        <p data-testid="routing-reason" className="text-sm text-ink">{r.reason}</p>
        {r.escalations.length > 0 && <p className="text-xs text-danger">Escalated {r.escalations.length} {r.escalations.length === 1 ? "time" : "times"}: not accepted in {cfg.settings.escalation_minutes} minutes.</p>}
        {!closed && <ItemActions t={t} cfg={cfg} actions={actions} admin={admin} />}

        {r.signoffs.length > 0 && (
          <section aria-label="Sign-offs" className="space-y-1">
            <h3 className="text-xs font-medium text-ink-muted">Sign-offs needed before it can close</h3>
            <ul className="space-y-1">
              {r.signoffs.map((s) => (
                <li key={s.id} className="flex flex-wrap items-center gap-2 text-sm">
                  <Badge tone={s.done_at ? "success" : "accent"}>{s.done_at ? "Released" : "Waiting"}</Badge>
                  <span>{s.team_name}: {s.label}</span>
                  {s.done_by && <span className="text-xs text-ink-muted">by {s.done_by.name}</span>}
                  {!s.done_at && (admin || isMember(cfg.teams.find((x) => x.id === s.team_id), ME)) && <Button size="sm" variant="primary" onClick={() => setError(actions.release(t, s.id) ?? "")}>Release</Button>}
                </li>
              ))}
            </ul>
          </section>
        )}

        {!closed && others.length > 0 && (
          <form aria-label="Hand off to another team" className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (!to) { setError("Pick the team."); return; } setError(actions.handOff(t, { team_id: to, mode, label, note }) ?? ""); setTo(""); setLabel(""); setNote(""); }}>
            <h3 className="text-xs font-medium text-ink-muted">Hand off</h3>
            <div className="flex flex-wrap items-end gap-2">
              <Field label="To team"><Select aria-label="Hand off to team" value={to} onChange={(e) => setTo(e.target.value)} className="w-40"><option value="">Pick a team</option>{others.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select></Field>
              <Field label="How"><Select aria-label="Hand-off kind" value={mode} onChange={(e) => setMode(e.target.value as "signoff" | "send")} className="w-44"><option value="signoff">Needs their sign-off</option><option value="send">Send to their queue</option></Select></Field>
              {mode === "signoff" && <Field label="Sign-off needed"><Input aria-label="Sign-off needed" value={label} onChange={(e) => setLabel(e.target.value)} placeholder={to === TEAM_IDS.quality ? "Quality release of the first parts" : "What they must confirm"} className="w-60" /></Field>}
            </div>
            <Field label="Note for them (the history comes with it)"><Input aria-label="Hand-off note" value={note} onChange={(e) => setNote(e.target.value)} className="w-full" /></Field>
            <Button type="submit" variant="primary">{mode === "signoff" ? "Ask for sign-off" : "Send"}</Button>
          </form>
        )}

        <form aria-label="CMMS ticket number" className="flex flex-wrap items-end gap-2" onSubmit={(e) => {
          e.preventDefault();
          const ref = cmmsRef(cmms);
          if (!ref) { setError("Type the CMMS ticket number, like WO-10442."); return; }
          const res = act([t.id], { kind: "link", link: { id: crypto.randomUUID(), kind: "related", target: "work_order", ref, label: `CMMS ${ref}`, href: null } });
          setError(res.skipped[0]?.message ?? ""); setCmms("");
        }}>
          <Field label="Linked CMMS ticket" hint="A reference only. Racklore never writes to your CMMS."><Input aria-label="CMMS ticket number" value={cmms} onChange={(e) => setCmms(e.target.value)} className="w-44" /></Field>
          <Button type="submit">Link</Button>
        </form>

        {canShareWithGuest(t) && viewer.id && (
          <section aria-label="Guest link" className="space-y-2">
            <h3 className="text-xs font-medium text-ink-muted">Guest link for an outside tech</h3>
            <p className="text-xs text-ink-muted">One ticket, read and comment, expires. They see nothing else.</p>
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Who is it for"><Input aria-label="Guest name" value={who} onChange={(e) => setWho(e.target.value)} placeholder="OEM service tech" className="w-48" /></Field>
              <Field label="Expires after"><Select aria-label="Guest link expires after" value={days} onChange={(e) => setDays(Number(e.target.value))} className="w-28">{GUEST_DAYS.map((d) => <option key={d} value={d}>{d} {d === 1 ? "day" : "days"}</option>)}</Select></Field>
              <Button onClick={async () => { const l = await access.createGuest(t.id, who, days, ME.id); setFresh(`${origin}${guestPath(l.token)}`); }}>Create link</Button>
            </div>
            {fresh && <p data-testid="guest-url" className="break-all rounded-md bg-surface-sunken px-3 py-2 font-mono text-xs">{fresh}</p>}
            {guests.length > 0 && <ul aria-label="Live guest links" className="space-y-1 text-sm">{guests.map((g) => <li key={g.token} className="flex items-center gap-2">{g.label} · expires {g.expires_at ? new Date(g.expires_at).toLocaleDateString() : ""}<Button size="sm" variant="ghost" onClick={() => access.revoke(g.token)}>Revoke</Button></li>)}</ul>}
          </section>
        )}
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      </div>
    </Card>
  );
}
