"use client";
/**
 * PartChip: a catalog number with its stock badge, everywhere a part shows (brief 108).
 *   1756-IB16  [3 on shelf · B12]  Reserve
 *   22F-D013N104  [0 on shelf · lead time 6 wk]
 *   1756-L61  [discontinued · alternate in stock]
 * Every chip on a page joins one batched availability call (features/parts: no N+1), cached for the page.
 * Read-only: "Reserve" opens the part's storeroom record; nothing is written to a CMMS. The chip shows stock only:
 * an alternate is "in stock" or not, and a rule verdict on the device page decides any replacement.
 */
import Link from "next/link";
import { Badge, CatalogNo, cx } from "@/components/ui/primitives";
import { usePartAvailability } from "@/features/parts/use-part-availability";
import { chipState, reserveHref } from "./part-chip-logic";

export interface PartChipProps {
  /** The part number as shown (any spelling: it is normalized for the lookup). */
  catalog: string;
  /** Count this plant's storerooms; null or omitted counts every plant. */
  plantId?: string | null;
  /** A listed successor / alternate: shown as "alternate in stock" when this part is discontinued. */
  alternate?: string | null;
  /** Hide the "Reserve" link (e.g. on the spares page itself). */
  noReserve?: boolean;
  /** False where there is no stock to show yet (a company being set up): the number alone, and nothing is asked. */
  stock?: boolean;
  /** Text shown instead of the catalog number (e.g. with its series). The badge still uses ``catalog``. */
  label?: string;
  /** Make the catalog number a link (e.g. to the device page). */
  href?: string;
  className?: string;
}

export function PartChip({ catalog, plantId, alternate, noReserve, stock = true, label, href, className }: PartChipProps) {
  const s = usePartAvailability(stock ? catalog : null, plantId ?? null);
  const alt = usePartAvailability(alternate ?? null, plantId ?? null);
  const text = label ?? catalog;
  return (
    <span data-part-chip={catalog} className={cx("inline-flex flex-wrap items-center gap-x-1.5 gap-y-0.5 align-baseline", className)}>
      {href ? <Link href={href} className="hover:underline"><CatalogNo>{text}</CatalogNo></Link> : <CatalogNo>{text}</CatalogNo>}
      {stock && s.state === "loading" && <span role="status" aria-label={`Loading stock of ${catalog}`} className="inline-block h-4 w-24 rounded bg-surface-sunken align-middle" />}
      {s.state === "error" && <Badge tone="neutral">stock not available</Badge>}
      {s.state === "done" && (() => {
        const c = chipState(s.item, alternate && alt.state === "done" ? alt.item : null);
        return (
          <>
            <span data-chip-state={c.state}><Badge tone={c.tone}><span className="sr-only">Stock: </span>{c.text}</Badge></span>
            {!noReserve && s.item.on_shelf_total > 0 && (
              <Link href={reserveHref(catalog, plantId)} className="text-xs font-medium text-accent-strong hover:underline"
                title="Open the storeroom record for this part">Reserve</Link>
            )}
          </>
        );
      })()}
    </span>
  );
}
