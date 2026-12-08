"use client";
/**
 * The "On the shelf" figure for a page header or stat tile, read from the same batched availability answer as
 * <PartAvailability>, so one page never shows two different shelf counts for one part.
 */
import type { ReactNode } from "react";
import { Skeleton, cx } from "@/components/ui/primitives";
import { usePartAvailability } from "./use-part-availability";

export function ShelfCount({ catalogNumber, plantId, mode = "count", fallback }: {
  catalogNumber: string; plantId?: string | null; mode?: "count" | "summary"; fallback?: ReactNode;
}) {
  const s = usePartAvailability(catalogNumber, plantId ?? null);
  if (s.state === "loading") return <Skeleton className={mode === "count" ? "h-7 w-10" : "h-4 w-32"} />;
  if (s.state === "error") return <>{fallback ?? "—"}</>;
  const { item } = s;
  if (mode === "count") return <span data-on-shelf-total={item.on_shelf_total}>{item.on_shelf_total}</span>;
  return <span className={cx(item.on_shelf_total === 0 ? "font-medium text-danger" : "text-success")}>{item.summary}</span>;
}
