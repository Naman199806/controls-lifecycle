"use client";
/**
 * Onboarding step 4, "Your first report": counts from the plant risk report, the export button,
 * what Unknown means (with a research request), and what to do next.
 * The counts come from the report's lifecycle statuses (rule data with cited sources); nothing here
 * says a part is compatible or safe to install.
 */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, ButtonLink, Card, CardHeader, EmptyState, Skeleton, Stat } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { ExportReportButton } from "@/features/reports/export-report-button";
import { reportPagePath } from "@/features/reports/report-url";
import { Notice } from "@/features/ingest/ui";
import { loadFirstReport, requestResearch, type FirstReport } from "./api";
import { firstReportCounts, NEXT_STEPS, nextStepHref, researchSummary } from "./logic";

export function FirstReportStep({ plantId, onAddData, onFinish }: {
  plantId: string | null;
  onAddData: () => void;
  onFinish: (href: string) => void;
}) {
  // Wrapped so "still loading" (data null) differs from "no plant" (value null).
  const first = useLoad(async () => ({ value: await loadFirstReport(plantId) }), [plantId]);

  if (first.error != null) {
    return (
      <Card className="space-y-3 px-4 py-4 sm:px-6">
        <h2 className="text-base font-semibold text-ink">Your first report</h2>
        <ErrorNotice error={first.error} />
        <Button className="h-10" onClick={first.reload}>Try again</Button>
      </Card>
    );
  }
  if (first.data == null) return <ReportStepSkeleton />;
  if (!first.data.value) {
    return (
      <EmptyState
        title="No plant yet"
        body="The first report covers one plant. Add a plant and line, then your first file."
        action={<Button variant="primary" className="h-11" onClick={onAddData}>Add your first data</Button>}
      />
    );
  }
  return <ReportBody first={first.data.value} onAddData={onAddData} onFinish={onFinish} onReload={first.reload} />;
}

function ReportStepSkeleton() {
  return (
    <Card className="space-y-4 px-4 py-4 sm:px-6" aria-busy="true" aria-label="Loading your first report">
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
  const { plant, report } = first;
  const c = firstReportCounts(report);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<string | null>(null);

  async function research() {
    setBusy(true); setError(null);
    try { setDone(researchSummary(await requestResearch(first))); onReload(); } catch (e) { setError(e); } finally { setBusy(false); }
  }

  if (c.parts === 0) {
    return (
      <Card className="px-4 py-4 sm:px-6 sm:py-5">
        <h2 className="text-base font-semibold text-ink">Your first report</h2>
        <div className="mt-3">
          <EmptyState
            title={`No parts in ${plant.name} yet`}
            body="The report lists every part with its lifecycle status and risk. Import an asset list, a PLC project or an OEM manual to fill it. An asset import still waiting for review shows here once confirmed."
            action={<Button variant="primary" className="h-11" onClick={onAddData}>Add your first data</Button>}
          />
        </div>
      </Card>
    );
  }

  return (
    <div className="space-y-4" data-testid="first-report">
      <Card>
        <CardHeader
          title={`Your first report: ${plant.name}`}
          subtitle={report.demo ? "Mock mode: lifecycle statuses are demo data for the sample controller." : `Report date ${report.cover.report_date}. Every status cites its source in the report.`}
          actions={<ExportReportButton scope="plant" id={plant.id} plantId={plant.id} />}
        />
        <div className="space-y-4 px-4 py-3">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5 sm:gap-4" aria-label="Report counts">
            <Stat label="Machines" value={c.machines} />
            <Stat label="Parts" value={c.parts} />
            <Stat label="End of Life" value={c.endOfLife} tone={c.endOfLife ? "accent" : undefined} />
            <Stat label="Discontinued" value={c.discontinued} tone={c.discontinued ? "danger" : undefined} />
            <Stat label="Unknown" value={c.unknown} hint="Not researched yet" />
          </div>

          <Notice tone="neutral" title={c.unknown ? `${c.unknown} part${c.unknown === 1 ? " is" : "s are"} Unknown` : "Every part has a lifecycle status"}>
            <p>
              Unknown means not researched yet, not that a part is safe. Racklore checks the maker&apos;s lifecycle pages and
              records the source with every status.
            </p>
            {c.unknown > 0 && (
              <div className="mt-2 flex flex-col gap-2 sm:flex-row sm:items-center">
                <Button className="h-10" onClick={() => void research()} disabled={busy}>{busy ? "Requesting…" : "Request research"}</Button>
                {done && <span role="status" className="text-xs text-ink">{done}</span>}
              </div>
            )}
          </Notice>
          {error != null && <ErrorNotice error={error} />}

          <div className="flex flex-col gap-2 sm:flex-row">
            <ButtonLink href={reportPagePath("plant", plant.id)} variant="primary" className="h-11">Open the plant risk report</ButtonLink>
            <Button className="h-11" onClick={onAddData}>Add more data</Button>
          </div>
        </div>
      </Card>

      <Card>
        <CardHeader title="What to do next" subtitle="Each step makes the report more accurate." />
        <ol className="grid gap-2 px-4 py-3 md:grid-cols-3">
          {NEXT_STEPS.map((s, i) => (
            <li key={s.id} className="flex flex-col gap-2 rounded-md border border-line px-3 py-3">
              <p className="text-sm font-semibold text-ink"><span className="tabular-nums text-ink-faint">{i + 1}.</span> {s.title}</p>
              <p className="text-xs text-ink-muted">{s.body}</p>
              <Button variant="ghost" className="mt-auto h-10 self-start" onClick={() => onFinish(nextStepHref(s.id, plant.id))}>{s.action}</Button>
            </li>
          ))}
        </ol>
      </Card>
    </div>
  );
}
