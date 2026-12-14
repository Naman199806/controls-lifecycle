"use client";
/** One routed item as a card: why it is here, who has it, and the buttons that fit the person looking (brief 200). Used by team queues, My work on a phone and a machine's QR page. */
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, cx, Field, Input, Select } from "@/components/ui/primitives";
import { minutesToEscalation } from "../action-routing/escalation";
import { canAssign, isMember } from "../action-routing/actions";
import type { RoutingConfig } from "../action-routing/types";
import { Avatar, KindBadge, PriorityBadge } from "../tickets/bits";
import { isOverdue } from "../tickets/logic";
import { ME } from "../tickets/store";
import type { Ticket } from "../tickets/types";
import { queueState } from "./logic";
import type { RoutingActions } from "./use-routing";

/** Take, Accept, Hand back, Assign for one item, for whoever is looking. Rule breaks show as a message under the buttons. */
export function ItemActions({ t, cfg, actions, admin, big = false }: { t: Ticket; cfg: RoutingConfig; actions: RoutingActions; admin: boolean; big?: boolean }) {
  const [mode, setMode] = useState<"" | "back" | "assign">("");
  const [reason, setReason] = useState("");
  const [to, setTo] = useState("");
  const [error, setError] = useState("");
  const team = cfg.teams.find((x) => x.id === t.routing?.team_id);
  const state = queueState(t);
  const holder = t.assignees[0];
  const mineNow = holder?.id === ME.id;
  const onTeam = admin || isMember(team, ME);
  const lead = canAssign(team, ME, admin);
  const run = (msg: string | null) => { setError(msg ?? ""); if (!msg) { setMode(""); setReason(""); setTo(""); } };
  const btn = big ? "h-12 px-5 text-base md:h-12" : "";
  const members = (team ? [...new Set([...team.member_ids, ...(team.lead_id ? [team.lead_id] : [])])] : []).map((id) => cfg.people.find((p) => p.id === id)).filter((p) => !!p);
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        {state === "offered" && mineNow && <Button variant="primary" className={btn} onClick={() => run(actions.accept(t))}>Accept</Button>}
        {state !== "accepted" && !mineNow && onTeam && <Button variant="primary" className={btn} onClick={() => run(actions.take(t))}>Take</Button>}
        {mineNow && <Button className={btn} onClick={() => setMode(mode === "back" ? "" : "back")}>Hand back</Button>}
        {lead && <Button className={btn} onClick={() => setMode(mode === "assign" ? "" : "assign")}>{holder ? "Reassign" : "Assign"}</Button>}
      </div>
      {mode === "back" && (
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); run(actions.handBack(t, reason)); }}>
          <Field label="Why are you handing it back?"><Input aria-label="Reason for handing back" value={reason} onChange={(e) => setReason(e.target.value)} className="w-64" /></Field>
          <Button variant="primary" type="submit">Hand back</Button>
        </form>
      )}
      {mode === "assign" && (
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); const p = cfg.people.find((x) => x.id === to); run(p ? actions.reassign(t, p, reason) : "Pick who it goes to."); }}>
          <Field label="Give it to">
            <Select aria-label="Give it to" value={to} onChange={(e) => setTo(e.target.value)} className="w-48">
              <option value="">Pick a person</option>
              {members.map((p) => p && <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </Field>
          <Field label="Reason"><Input aria-label="Reason for assigning" value={reason} onChange={(e) => setReason(e.target.value)} className="w-56" /></Field>
          <Button variant="primary" type="submit">Assign</Button>
        </form>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}

export function QueueItem({ t, cfg, actions, admin, today, nowMs, big = false }: {
  t: Ticket; cfg: RoutingConfig; actions: RoutingActions; admin: boolean; today: string; nowMs: number; big?: boolean;
}) {
  const state = queueState(t);
  const holder = t.assignees[0];
  const left = nowMs ? minutesToEscalation(t, cfg, new Date(nowMs)) : null;
  return (
    <li data-testid="queue-item" data-state={state} className="space-y-2 rounded-lg border border-line bg-surface p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <Link href={`/tickets/${encodeURIComponent(t.id)}`} className={cx("font-medium text-ink hover:underline [overflow-wrap:anywhere]", big ? "text-base" : "text-sm")}>
            <span className="text-ink-muted">{t.number}</span> {t.title}
          </Link>
          <p className="text-xs text-ink-muted">{[t.machine_name, t.line_name].filter(Boolean).join(" · ")}{t.fault_code ? ` · fault ${t.fault_code}` : ""}</p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <PriorityBadge p={t.priority} /><KindBadge k={t.kind} />
          {isOverdue(t, today) && <Badge tone="danger">Overdue</Badge>}
          {(t.routing?.escalation_level ?? 0) > 0 && <Badge tone="danger">Escalated</Badge>}
          {(t.routing?.signoffs ?? []).some((s) => !s.done_at) && <Badge tone="accent">Needs sign-off</Badge>}
        </div>
      </div>
      {t.routing && <p data-testid="routing-reason" className="text-xs text-ink-muted">{t.routing.reason}</p>}
      <p className="flex flex-wrap items-center gap-2 text-sm">
        {state === "unassigned" && <Badge tone="accent">Unassigned</Badge>}
        {state === "offered" && holder && <span className="inline-flex items-center gap-1.5"><Avatar person={holder} />Offered to {holder.name}, not accepted yet</span>}
        {state === "accepted" && holder && <span className="inline-flex items-center gap-1.5"><Avatar person={holder} />{holder.name} has it</span>}
        {state === "offered" && left !== null && <span className="text-xs text-ink-muted">Escalates in {left} min if not accepted</span>}
      </p>
      <ItemActions t={t} cfg={cfg} actions={actions} admin={admin} big={big} />
    </li>
  );
}
