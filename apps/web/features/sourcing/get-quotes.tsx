"use client";
/**
 * Pieces other screens mount (see the PR's integration notes):
 * - `GetQuotesButton`: the "Get quotes" action on a part (brief 90's PartAvailability actions, device page, spares,
 *   lifecycle). Opens a new request for quote prefilled with the part, line and where it was clicked.
 * - `OnOrderNote`: "2 on order · Phoenix Rebuild · expected 2026-12-22" next to the shelf count on spares and
 *   lifecycle views. Read-only.
 */
import Link from "next/link";
import { ButtonLink } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { onOrder } from "./api";
import { getQuotesHref, onOrderText } from "./logic";
import type { RfqSource } from "./types";

export function GetQuotesButton({ catalog, lineId, machineId, deviceId, qty, manufacturer, from, safety, size = "sm" }: {
  catalog: string; lineId?: string | null; machineId?: string | null; deviceId?: string | null; qty?: number;
  manufacturer?: string | null; from: RfqSource; safety?: boolean; size?: "sm" | "md";
}) {
  return (
    <ButtonLink size={size} variant="ghost" title="Ask your suppliers for price and lead time. Nothing is ordered."
      href={getQuotesHref({ catalog, line: lineId, machine: machineId, device: deviceId, qty, manufacturer, from, safety })}>
      Get quotes
    </ButtonLink>
  );
}

export function OnOrderNote({ catalog, lineId }: { catalog: string; lineId?: string | null }) {
  const { data } = useLoad(() => onOrder([catalog], lineId), [catalog, lineId]);
  const items = data?.flatMap((p) => p.items) ?? [];
  const text = onOrderText(items);
  if (!text) return null;
  return (
    <span className="text-xs text-info" data-testid="on-order">
      <Link href={items[0].href} className="underline underline-offset-2 hover:text-ink">{text}</Link>
    </span>
  );
}
