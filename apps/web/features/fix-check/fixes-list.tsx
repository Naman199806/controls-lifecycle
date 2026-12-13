"use client";
/** "Fixes this month" (brief 185): each fix made from a biggest loss, its owner, whether it is working, and minutes not lost so far. */
import Link from "next/link";
import { Badge } from "@/components/ui/primitives";
import { STATUS_LABEL } from "@/features/work-orders/orders-logic";
import { useOrders, useToday } from "@/features/work-orders/orders-store";
import type { Order } from "@/features/work-orders/orders-types";
import type { FixState } from "./check";
import { doneAt, fixesThisMonth } from "./fixes";
import { useFixResult } from "./use-fix-check";

const TONE: Record<FixState, "success" | "danger" | "info" | "neutral"> = { working: "success", not_working: "danger", too_early: "info", no_baseline: "neutral" };

export function FixesThisMonth({ lineId, machineId }: { lineId?: string; machineId?: string }) {
  const { ready, orders } = useOrders();
  const today = useToday();
  const fixes = ready && today ? fixesThisMonth(orders, `${today}T12:00:00Z`, { lineId, machineId }) : [];
  return (
    <section aria-labelledby="fixes-h" className="mb-5 min-w-0 rounded-lg border border-line bg-surface shadow-card">
      <h2 id="fixes-h" className="border-b border-line px-4 py-3 text-sm font-semibold text-ink">Fixes this month</h2>
      {fixes.length === 0 ? <p className="px-4 py-3 text-sm text-ink-muted">No fixes yet. Use &ldquo;Act on this&rdquo; on the biggest loss and it is followed here.</p> : (
        <ul className="divide-y divide-line">{fixes.map((o) => <FixRow key={o.id} order={o} today={today} />)}</ul>
      )}
    </section>
  );
}

function FixRow({ order: o, today }: { order: Order; today: string }) {
  const { result, loading } = useFixResult(o, today);
  return (
    <li className="grid gap-1 px-4 py-3 text-sm sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,2fr)]">
      <div className="min-w-0">
        <Link className="font-medium text-accent-strong hover:underline" href={`/work-orders/${encodeURIComponent(o.id)}`}>{o.title}</Link>
        <p className="text-xs text-ink-muted">{o.fault_code} on {o.machine_name}</p>
      </div>
      <p className="text-ink-muted">{o.assignee?.name ?? "No owner"}</p>
      <div aria-label={`Result for ${o.title}`}>
        {!doneAt(o) ? <Badge>{`Not done yet · ${STATUS_LABEL[o.status]}`}</Badge>
          : loading || !result ? <span className="text-ink-muted">Counting…</span>
          : <><Badge tone={TONE[result.state]}>{result.text}</Badge>
              {result.state !== "no_baseline" && <p className="mt-1 text-xs text-ink-muted">{result.minutesSaved} min not lost so far · MTTR {result.before.mttr ?? "–"} → {result.after.mttr ?? "–"} min</p>}</>}
      </div>
    </li>
  );
}
