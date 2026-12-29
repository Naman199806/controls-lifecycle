"use client";
/** The limits, written out before the run starts and again on the result. */
import { useMachineTestT } from "@/lib/i18n/machinetest";
import type { Limits } from "./api";

export function WrittenLimits({ limits }: { limits: Limits }) {
  const { t } = useMachineTestT();
  const rows: [string, number][] = [
    ["limit_stops", limits.stop_s], ["limit_parts", limits.counter_read_s], ["limit_outage", limits.pull_minutes],
    ["limit_clock", limits.clock_s], ["limit_late", limits.late_p95_s],
    ["limit_share", Math.round(limits.read_share * 100)], ["limit_short", limits.min_minutes],
  ];
  return (
    <div>
      <h3 className="text-sm font-semibold text-ink">{t("machinetest.limits")}</h3>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-ink-muted">
        {rows.map(([key, n]) => <li key={key}>{t(`machinetest.${key}`, { n })}</li>)}
      </ul>
    </div>
  );
}
