"use client";
/** Brief 347: the estimate a project was kept with, beside what its result check measured. It is never edited. */
import { Card, CardHeader, cx } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { formatDate } from "@/lib/i18n/locale";
import { useT } from "@/lib/i18n/use-locale";
import { getProjectEstimate } from "./try-api";
import { basisText, changeWords, measuredText, noteText, points } from "./try-logic";
import { WhatIfLink } from "./what-if-link";

export function ProjectEstimateCard({ projectId, lineId, machineId, status }: {
  projectId: string; lineId: string; machineId: string | null; status: string;
}) {
  const { t, locale } = useT();
  const data = useLoad(() => getProjectEstimate(projectId), [projectId, status]);
  const e = data.data;
  const kept = e?.estimate && e.kind && e.amount != null && e.station_name && e.basis ? e : null;
  return (
    <>
      <div><WhatIfLink lineId={lineId} machineId={machineId} reason={kept?.reason} /></div>
      {kept && (
        <Card aria-label={t("try_change.estimate_title")}>
          <CardHeader title={t("try_change.estimate_title")}
            subtitle={t("try_change.estimate_made", { date: formatDate(locale, kept.made_at!, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) })} />
          <div className="space-y-3 px-4 py-3">
            <p className="text-sm text-ink">{changeWords(t, { kind: kept.kind!, amount: kept.amount!, station_name: kept.station_name!, reason: kept.reason })}</p>
            <dl className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-md bg-surface-sunken px-3 py-2">
                <dt className="text-xs font-medium text-ink-muted">{t("try_change.estimate_label")}</dt>
                <dd data-testid="estimate-value" className="text-base font-semibold text-ink">{t("try_change.estimate_value", { range: points(locale, t, kept.estimate!.oee_points) })}</dd>
              </div>
              <div className="rounded-md bg-surface-sunken px-3 py-2">
                <dt className="text-xs font-medium text-ink-muted">{t("try_change.measured_label")}</dt>
                <dd data-testid="measured-value" className="text-sm text-ink">{measuredText(locale, t, kept)}</dd>
              </div>
            </dl>
            {kept.judged !== "not_measured" && (
              <p data-testid="estimate-judged" className={cx("text-sm font-semibold", kept.judged === "below" ? "text-danger" : "text-ink")}>
                {t(`try_change.judged.${kept.judged}`)}
              </p>
            )}
            <ul className="space-y-1 text-xs text-ink-muted">
              {basisText(locale, t, { basis: kept.basis!, station_name: kept.station_name!, reason: kept.reason }).map((l) => <li key={l}>{l}</li>)}
              {kept.assumed.map((n, i) => <li key={`${n.code}-${i}`}>{noteText(locale, t, "assumed", n)}</li>)}
            </ul>
          </div>
        </Card>
      )}
    </>
  );
}
