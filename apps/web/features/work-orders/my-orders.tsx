"use client";
/** My work, tickets part (briefs 179, 195): what is assigned to me, overdue then due today first. Big targets for a phone. */
import Link from "next/link";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useOnline } from "../offline";
import type { Shown, StatusUpdate } from "./offline-orders";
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

const WHERE = (v: string) => CHOICES.find(([k]) => k === v)?.[1] ?? v;
const choiceOf = (u: StatusUpdate) => (u.to === "waiting" ? `waiting:${u.wait_reason}` : u.to === "done" ? `done:${u.close_reason}` : u.to);
// Brief 294: the offline queue is loaded after first paint, not with every page that lists orders.
const OfflineOrders = dynamic(() => import("./offline-orders"), { ssr: false });
type Mine = ReturnType<typeof myWork>;

export function MyOrders() {
  const { ready, orders, act } = useTickets();
  const today = useToday();
  const online = useOnline();
  useEffect(() => { void import("../offline/device"); }, []);   // fetched while there is signal, so queueing works when there is none
  // Memoised: a new array every render would make the offline part save and report again, in a loop.
  const live = useMemo(() => (ready ? myWork(orders, ME.id, today) : null), [ready, orders, today]);
  const [shown, setShown] = useState<Shown<Mine>>({ data: null, savedAt: null });
  const onShown = useCallback((s: Shown<unknown>) => setShown(s as Shown<Mine>), []);
  const mine = live ?? shown.data ?? [];
  const apply = useCallback((id: string, to: string, wait_reason?: string, close_reason?: string) =>
    act([id], { kind: "status", to: to as Ticket["status"], wait_reason: wait_reason as WaitReason | undefined, close_reason: close_reason as CloseReason | undefined }), [act]);

  const choose = (o: Ticket, v: string) => {
    const [status, reason] = v.split(":");
    const wait_reason = status === "waiting" ? reason : undefined, close_reason = status === "done" ? reason : undefined;
    if (online) { apply(o.id, status, wait_reason, close_reason); return; }
    const u: StatusUpdate = { ticketId: o.id, number: o.number, baseStatus: o.status, to: status, wait_reason, close_reason };
    void import("../offline/device").then(({ makeItem, queueOffline }) =>
      queueOffline(makeItem({ kind: "work_order", target: `work_order:${o.id}`, label: `${o.number}: ${WHERE(v)}`, payload: u }))).catch(() => undefined);
  };
  if (!ready && !shown.data) return null;
  return (
    <Card>
      <OfflineOrders live={live} orders={orders} act={apply} describe={(u) => WHERE(choiceOf(u))} statusLabel={(x) => STATUS_LABEL[x]} onShown={onShown} />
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
              <Select aria-label={`Status of ${o.number}`} value={current(o as Ticket)} className="h-12 w-52 text-base" onChange={(e) => choose(o as Ticket, e.target.value)}>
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
