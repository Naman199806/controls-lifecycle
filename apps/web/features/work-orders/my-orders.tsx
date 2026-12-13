"use client";
/** My work, work orders part (brief 179): what is assigned to me, overdue then due today first. Big targets for a phone. */
import Link from "next/link";
import { Badge, Card, CardHeader, cx, Select } from "@/components/ui/primitives";
import { myWork, PRIORITY_LABEL, STATUS_LABEL } from "./orders-logic";
import { ME, useOrders, useToday } from "./orders-store";
import { STATUSES, type OrderStatus } from "./orders-types";
import { PRIORITY_TONE } from "./orders-view";

const WHEN = { overdue: "Overdue", today: "Due today", later: "Coming up", none: "No date" } as const;

export function MyOrders() {
  const { ready, orders, act } = useOrders();
  const today = useToday();
  if (!ready) return null;
  const mine = myWork(orders, ME.id, today);
  return (
    <Card>
      <CardHeader title={<span className="flex items-center gap-2">Assigned to me <Badge tone={mine.length ? "accent" : "neutral"}>{mine.length}</Badge></span>}
        actions={<Link href="/work-orders" className="inline-flex min-h-10 items-center text-sm text-accent-strong hover:underline">All work orders</Link>} />
      {mine.length === 0 ? (
        <p className="px-4 py-3 text-sm text-ink-muted">Nothing is assigned to you. When a planner assigns you an order it shows up here.</p>
      ) : (
        <ul className="divide-y divide-line" aria-label="Work orders assigned to me">
          {mine.map(({ order: o, when }) => (
            <li key={o.id} data-testid="my-order" className="flex flex-wrap items-center gap-3 px-4 py-3">
              <Link href={`/work-orders/${encodeURIComponent(o.id)}`} className="flex min-h-12 min-w-56 flex-1 flex-col justify-center">
                <span className="text-base font-medium text-ink">{o.number} · {o.title}</span>
                <span className="text-sm text-ink-muted">{o.machine_name ?? "No machine"}{o.line_name ? ` · ${o.line_name}` : ""}</span>
              </Link>
              <span className={cx("text-sm font-medium", when === "overdue" ? "text-danger" : "text-ink")}>
                {WHEN[when]}{o.due_on && when !== "today" ? ` · ${o.due_on}` : ""}
              </span>
              <Badge tone={PRIORITY_TONE[o.priority]}>{PRIORITY_LABEL[o.priority]}</Badge>
              <Select aria-label={`Status of ${o.number}`} value={o.status} className="h-12 w-44 text-base"
                onChange={(e) => act([o.id], { kind: "status", to: e.target.value as OrderStatus })}>
                {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
              </Select>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
