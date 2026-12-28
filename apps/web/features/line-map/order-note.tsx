"use client";
/** Said instead of naming the machine that holds the line back, when the clocks cannot settle the order (brief 366). */
import type { LiveMachine } from "../live/types";
import { amount } from "../source-clock/logic";
import { useConnectT } from "@/lib/i18n/connect";

export function OrderNote({ order, machines }: {
  order: { first: string; other: string; by: number } | null; machines: ReadonlyArray<LiveMachine>;
}) {
  const { t } = useConnectT();
  if (!order) return null;
  const name = (id: string) => machines.find((m) => m.id === id)?.name ?? id;
  return (
    <p role="status" data-testid="order-note" className="mb-3 rounded-md border border-accent bg-accent-soft px-3 py-2 text-sm text-ink">
      {t("clock.order", { first: name(order.first), other: name(order.other), amount: amount(order.by, t) })}
    </p>
  );
}
