"use client";
/** "Not read" notice (briefs 336, 358) for the line's page, the KPI view, the shift handover, the weekly review and the
 *  cockpit: how long, which machines, and that the numbers are from the rest. Nothing missing: nothing is shown. */
import { useT } from "@/lib/i18n/use-locale";
import { gapLines, gapMinutes, lengthText, type KpiGap } from "./gaps";

export interface NotRead { gaps: KpiGap[]; machines: string[] }

export function NotReadNotice({ value, className = "" }: { value?: NotRead | null; className?: string }) {
  if (!value) return null;
  return <GapNotice gaps={value.gaps} machines={value.machines} className={className} />;
}

export function GapNotice({ gaps, machines = [], className = "" }: { gaps: KpiGap[]; machines?: string[]; className?: string }) {
  const { t, locale } = useT();
  if (!gaps.length) return null;
  const lines = gapLines(gaps, t, locale);
  const time = lengthText(gapMinutes(gaps), t);
  return (
    <section className={`rounded-lg border border-line bg-surface px-4 py-3 shadow-card ${className}`} data-link-gaps aria-label={t("not_read.label")}>
      <h2 className="text-sm font-medium text-ink">{gaps.length === 1 ? t("not_read.title_one") : t("not_read.title_other", { n: gaps.length })}</h2>
      <p className="text-sm text-ink" data-testid="not-read-what">
        {machines.length ? t("not_read.what_machines", { time, machines: machines.join(", ") }) : t("not_read.what", { time })}
      </p>
      <p className="text-sm text-ink-muted">{t("not_read.rule")}</p>
      <ul className="mt-1 list-disc break-words pl-4 text-sm tabular-nums text-ink">
        {lines.slice(-5).map((l, i) => <li key={`${i}-${l}`}>{l}</li>)}
      </ul>
      {lines.length > 5 && <p className="text-xs text-ink-muted">{t("not_read.latest", { n: lines.length })}</p>}
    </section>
  );
}
