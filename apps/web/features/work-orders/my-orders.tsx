"use client";
/** My work, tickets part (briefs 179, 195): what is assigned to me, overdue then due today first. Big targets for a phone. */
import Link from "next/link";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useOnline } from "../offline";
import { formatDate, type Translate } from "../../lib/i18n/index";
import { useT } from "@/lib/i18n/use-locale";
import type { Shown, StatusUpdate } from "./offline-orders";
import { Badge, Card, CardHeader, cx, Select } from "@/components/ui/primitives";
import { PRIORITY_TONE } from "../tickets/bits";
import { myWork } from "../tickets/logic";
import { ME, useTickets, useToday } from "../tickets/store";
import type { CloseReason, Ticket, WaitReason } from "../tickets/types";

/** One select, every choice complete: a reason is part of the choice, so nothing is guessed. */
const choices = (t: Translate): [string, string][] => [
  ["todo", t("work.status_todo")], ["in_progress", t("work.status_in_progress")],
  ...(["parts", "vendor", "approval"] as WaitReason[]).map((r): [string, string] => [`waiting:${r}`, t(`work.wait_${r}`)]),
  ...(["fixed", "not_a_problem", "wont_fix"] as CloseReason[]).map((r): [string, string] => [`done:${r}`, t(`work.close_${r}`)]),
];
const current = (t: Ticket) => (t.status === "waiting" ? `waiting:${t.wait_reason ?? "parts"}` : t.status);

const where = (list: [string, string][], v: string) => list.find(([k]) => k === v)?.[1] ?? v;
const choiceOf = (u: StatusUpdate) => (u.to === "waiting" ? `waiting:${u.wait_reason}` : u.to === "done" ? `done:${u.close_reason}` : u.to);
// Brief 294: the offline queue is loaded after first paint, not with every page that lists orders.
const OfflineOrders = dynamic(() => import("./offline-orders"), { ssr: false });
type Mine = ReturnType<typeof myWork>;

export function MyOrders() {
  const { t, locale } = useT();
  const list = choices(t);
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
      queueOffline(makeItem({ kind: "work_order", target: `work_order:${o.id}`, label: `${o.number}: ${where(list, v)}`, payload: u }))).catch(() => undefined);
  };
  if (!ready && !shown.data) return null;
  return (
    <Card>
      <OfflineOrders live={live} orders={orders} act={apply} describe={(u) => where(list, choiceOf(u))} statusLabel={(x) => t(`work.status_${x}`)} onShown={onShown} />
      <CardHeader title={<span className="flex items-center gap-2">{t("work.assigned")} <Badge tone={mine.length ? "accent" : "neutral"}>{mine.length}</Badge></span>}
        actions={<Link href="/tickets" className="inline-flex min-h-10 items-center text-sm text-accent-strong hover:underline">{t("work.all_tickets")}</Link>} />
      {mine.length === 0 ? (
        <p className="px-4 py-3 text-sm text-ink-muted">{t("work.nothing_assigned")}</p>
      ) : (
        <ul className="divide-y divide-line" aria-label={t("work.assigned_list")}>
          {mine.map(({ order: o, when }) => (
            <li key={o.id} data-testid="my-order" className="flex flex-wrap items-center gap-3 px-4 py-3">
              <Link href={`/tickets/${encodeURIComponent(o.id)}`} className="flex min-h-12 min-w-56 flex-1 flex-col justify-center">
                <span className="text-base font-medium text-ink">{o.number} · {o.title}</span>
                <span className="text-sm text-ink-muted">{o.machine_name ?? t("work.no_machine")}{o.line_name ? ` · ${o.line_name}` : ""}</span>
              </Link>
              <span className={cx("text-sm font-medium", when === "overdue" ? "text-danger" : "text-ink")}>
                {t(`work.${when}`)}{o.due_on && when !== "today" ? ` · ${formatDate(locale, `${o.due_on}T12:00:00`, { month: "short", day: "numeric" })}` : ""}
              </span>
              <Badge tone={PRIORITY_TONE[o.priority]}>{t(`priority.${o.priority}`)}</Badge>
              <Select aria-label={t("work.status_of", { n: o.number })} value={current(o as Ticket)} className="h-12 w-52 text-base" onChange={(e) => choose(o as Ticket, e.target.value)}>
                {!list.some(([v]) => v === current(o as Ticket)) && <option value={current(o as Ticket)}>{t(`work.status_${o.status}`)}</option>}
                {list.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </Select>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
