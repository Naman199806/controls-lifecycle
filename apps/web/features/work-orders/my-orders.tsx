"use client";
/** My work, tickets part (briefs 179, 195): what is assigned to me, overdue then due today first. Big targets for a phone. */
import Link from "next/link";
import { Badge, Card, CardHeader, cx, Select } from "@/components/ui/primitives";
import { PRIORITY_TONE } from "../tickets/bits";
import { CLOSE_LABEL, myWork, PRIORITY_LABEL, STATUS_LABEL, WAIT_LABEL } from "../tickets/logic";
import { ME, useTickets, useToday } from "../tickets/store";
import type { CloseReason, Ticket, WaitReason } from "../tickets/types";

const WHEN = { overdue: "Overdue", today: "Due today", later: "Coming up", none: "No date" } as const;

/** One select, every choice complete: a reason is part of the choice, so nothing is guessed. */
const CHOICES: [string, string][] = [
  ["todo", STATUS_LABEL.todo], ["in_progress", STATUS_LABEL.in_progress],
  ...(["parts", "vendor", "approval"] as WaitReason[]).map((r): [string, string] => [`waiting:${r}`, `Waiting: ${WAIT_LABEL[r]}`]),
  ...(["fixed", "not_a_problem", "wont_fix"] as CloseReason[]).map((r): [string, string] => [`done:${r}`, `Done: ${CLOSE_LABEL[r]}`]),
];
const current = (t: Ticket) => (t.status === "waiting" ? `waiting:${t.wait_reason ?? "parts"}` : t.status);

export function MyOrders() {
  const { ready, orders, act } = useTickets();
  const today = useToday();
  if (!ready) return null;
  const mine = myWork(orders, ME.id, today);
  const choose = (id: string, v: string) => {
    const [status, reason] = v.split(":");
    act([id], { kind: "status", to: status as Ticket["status"], wait_reason: status === "waiting" ? (reason as WaitReason) : undefined, close_reason: status === "done" ? (reason as CloseReason) : undefined });
  };
  return (
    <Card>
      <CardHeader title={<span className="flex items-center gap-2">Assigned to me <Badge tone={mine.length ? "accent" : "neutral"}>{mine.length}</Badge></span>}
        actions={<Link href="/tickets" className="inline-flex min-h-10 items-center text-sm text-accent-strong hover:underline">All tickets</Link>} />
      {mine.length === 0 ? (
        <p className="px-4 py-3 text-sm text-ink-muted">Nothing is assigned to you. When someone assigns you a ticket it shows up here.</p>
      ) : (
        <ul className="divide-y divide-line" aria-label="Tickets assigned to me">
          {mine.map(({ order: o, when }) => (
            <li key={o.id} data-testid="my-order" className="flex flex-wrap items-center gap-3 px-4 py-3">
              <Link href={`/tickets/${encodeURIComponent(o.id)}`} className="flex min-h-12 min-w-56 flex-1 flex-col justify-center">
                <span className="text-base font-medium text-ink">{o.number} · {o.title}</span>
                <span className="text-sm text-ink-muted">{o.machine_name ?? "No machine"}{o.line_name ? ` · ${o.line_name}` : ""}</span>
              </Link>
              <span className={cx("text-sm font-medium", when === "overdue" ? "text-danger" : "text-ink")}>
                {WHEN[when]}{o.due_on && when !== "today" ? ` · ${o.due_on}` : ""}
              </span>
              <Badge tone={PRIORITY_TONE[o.priority]}>{PRIORITY_LABEL[o.priority]}</Badge>
              <Select aria-label={`Status of ${o.number}`} value={current(o as Ticket)} className="h-12 w-52 text-base" onChange={(e) => choose(o.id, e.target.value)}>
                {!CHOICES.some(([v]) => v === current(o as Ticket)) && <option value={current(o as Ticket)}>{STATUS_LABEL[o.status]}</option>}
                {CHOICES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </Select>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
