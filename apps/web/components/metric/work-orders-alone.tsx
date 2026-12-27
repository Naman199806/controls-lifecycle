"use client";
/** Brief 364: the baseline is from work orders and this week from the stop log. When work orders cover both, the
 *  like-for-like figure is shown under the stop log's number, named as work orders alone. It never replaces it. */
import { useT } from "@/lib/i18n/use-locale";
import { minutesText } from "@/features/metric-source/format";

export function WorkOrdersAlone({ figures }: { figures?: { this_week: number; baseline_week: number } | null }) {
  const { t } = useT();
  if (!figures) return null;
  const diff = Math.round(figures.this_week) - Math.round(figures.baseline_week);
  const key = diff < 0 ? "downtime.orders_down" : diff > 0 ? "downtime.orders_up" : "downtime.orders_same";
  return (
    <p className="text-xs text-ink-muted" data-testid="work-orders-alone">
      {t(key, { now: minutesText(figures.this_week), before: minutesText(figures.baseline_week) })}
    </p>
  );
}
