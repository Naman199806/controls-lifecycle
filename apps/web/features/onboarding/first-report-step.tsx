"use client";
/**
 * Onboarding step 5, "Your first report": counts from the plant risk report, the export button,
 * what Unknown means (with a research request), and what to do next.
 * The counts come from the report's lifecycle statuses (rule data with cited sources); nothing here
 * says a part is compatible or safe to install.
 */
import { useState } from "react";
import { Button, ButtonLink, Card, CardHeader, EmptyState, Skeleton, Stat } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ExportReportButton } from "@/features/reports/export-report-button";
import { reportPagePath } from "@/features/reports/report-url";
import { Notice } from "@/features/ingest/ui";
import { PlainError } from "@/features/signin/plain-error";
import { useSetupT } from "@/lib/i18n/setup";
import { loadFirstReport, requestResearch, type FirstReport } from "./api";
import { firstReportCounts, NEXT_STEPS, nextStepHref, researchSummary } from "./logic";

export function FirstReportStep({ plantId, onAddData, onFinish }: {
  plantId: string | null;
  onAddData: () => void;
  onFinish: (href: string) => void;
}) {
  const { t } = useSetupT();
  // Wrapped so "still loading" (data null) differs from "no plant" (value null).
  const first = useLoad(async () => ({ value: await loadFirstReport(plantId) }), [plantId]);

  if (first.error != null) {
    return (
      <Card className="space-y-3 px-4 py-4 sm:px-6">
        <h2 className="text-base font-semibold text-ink">{t("setup.label_5")}</h2>
        <PlainError error={first.error} />
        <Button className="h-10" onClick={first.reload}>{t("err.retry")}</Button>
      </Card>
    );
  }
  if (first.data == null) return <ReportStepSkeleton />;
  if (!first.data.value) {
    return (
      <EmptyState
        title={t("setup.no_plant")}
        body={t("setup.no_plant_body")}
        action={<Button variant="primary" className="h-11" onClick={onAddData}>{t("setup.add_first")}</Button>}
      />
    );
  }
  return <ReportBody first={first.data.value} onAddData={onAddData} onFinish={onFinish} onReload={first.reload} />;
}

function ReportStepSkeleton() {
  const { t } = useSetupT();
  return (
    <Card className="space-y-4 px-4 py-4 sm:px-6" aria-busy="true" aria-label={t("setup.report_loading")}>
      <Skeleton className="h-5 w-48" />
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5 sm:gap-4">
        {Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-20" />)}
      </div>
      <Skeleton className="h-10 w-64" />
    </Card>
  );
}

function ReportBody({ first, onAddData, onFinish, onReload }: {
  first: FirstReport; onAddData: () => void; onFinish: (href: string) => void; onReload: () => void;
}) {
  const { t } = useSetupT();
  const { plant, report } = first;
  const c = firstReportCounts(report);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<{ requested: number; failed: number } | null>(null);

  async function research() {
    setBusy(true); setError(null);
    try { setDone(await requestResearch(first)); onReload(); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  if (c.parts === 0) {
    return (
      <Card className="px-4 py-4 sm:px-6 sm:py-5">
        <h2 className="text-base font-semibold text-ink">{t("setup.label_5")}</h2>
        <div className="mt-3">
          <EmptyState
            title={t("setup.no_parts", { plant: plant.name })}
            body={t("setup.no_parts_body")}
            action={<Button variant="primary" className="h-11" onClick={onAddData}>{t("setup.add_first")}</Button>}
          />
        </div>
      </Card>
    );
  }

  return (
    <div className="space-y-4" data-testid="first-report">
      <Card>
        <CardHeader
          title={t("setup.report_title", { plant: plant.name })}
          subtitle={report.demo ? t("setup.report_demo") : t("setup.report_date", { date: report.cover.report_date })}
          actions={<ExportReportButton scope="plant" id={plant.id} plantId={plant.id} />}
        />
        <div className="space-y-4 px-4 py-3">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5 sm:gap-4" aria-label={t("setup.counts")}>
            <Stat label={t("setup.machines")} value={c.machines} />
            <Stat label={t("setup.parts")} value={c.parts} />
            <Stat label={t("setup.eol")} value={c.endOfLife} tone={c.endOfLife ? "accent" : undefined} />
            <Stat label={t("setup.discontinued")} value={c.discontinued} tone={c.discontinued ? "danger" : undefined} />
            <Stat label={t("setup.unknown")} value={c.unknown} hint={t("setup.unknown_hint")} />
          </div>

          <Notice tone="neutral" title={c.unknown ? t("setup.unknown_parts", { n: c.unknown }) : t("setup.all_known")}>
            <p>{t("setup.unknown_body")}</p>
            {c.unknown > 0 && (
              <div className="mt-2 flex flex-col gap-2 sm:flex-row sm:items-center">
                <Button className="h-10" onClick={() => void research()} disabled={busy}>{t(busy ? "setup.requesting" : "setup.research")}</Button>
                {done && <span role="status" className="text-xs text-ink">{researchSummary(done, t)}</span>}
              </div>
            )}
          </Notice>
          {error != null && <PlainError error={error} />}

          <div className="flex flex-col gap-2 sm:flex-row">
            <ButtonLink href={reportPagePath("plant", plant.id)} variant="primary" className="h-11">{t("setup.open_report")}</ButtonLink>
            <Button className="h-11" onClick={onAddData}>{t("setup.add_more")}</Button>
          </div>
        </div>
      </Card>

      <Card>
        <CardHeader title={t("setup.next_title")} subtitle={t("setup.next_sub")} />
        <ol className="grid gap-2 px-4 py-3 md:grid-cols-3">
          {NEXT_STEPS.map((s, i) => (
            <li key={s.id} className="flex flex-col gap-2 rounded-md border border-line px-3 py-3">
              <p className="text-sm font-semibold text-ink"><span className="tabular-nums text-ink-faint">{i + 1}.</span> {t(`setup.next_${s.id}_title`)}</p>
              <p className="text-xs text-ink-muted">{t(`setup.next_${s.id}_body`)}</p>
              <Button variant="ghost" className="mt-auto h-10 self-start" onClick={() => onFinish(nextStepHref(s.id, plant.id))}>{t(`setup.next_${s.id}_action`)}</Button>
            </li>
          ))}
        </ol>
      </Card>
    </div>
  );
}
