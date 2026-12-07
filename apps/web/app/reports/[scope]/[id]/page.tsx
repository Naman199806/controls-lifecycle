"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, ButtonLink, EmptyState, Skeleton } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getReport, REPORTS_USE_API } from "@/features/reports/api";
import { ExportReportButton } from "@/features/reports/export-report-button";
import { isReportScope } from "@/features/reports/report-url";
import { PRINT_CSS, ReportView } from "@/features/reports/report-view";

function ReportSkeleton() {
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Loading report">
      <Skeleton className="h-4 w-48" />
      <Skeleton className="h-7 w-80" />
      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        {Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-20" />)}
      </div>
      {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-10" />)}
    </div>
  );
}

function ReportPageInner() {
  const { scope, id } = useParams<{ scope: string; id: string }>();
  const valid = isReportScope(scope);
  const report = useLoad(async () => (valid ? getReport(scope, id) : null), [scope, id]);

  if (!valid) {
    return <EmptyState title="Unknown report" body="Risk reports exist for a plant or a machine." action={<ButtonLink href="/plants">Go to plants</ButtonLink>} />;
  }
  const back = scope === "plant" ? `/plants/${encodeURIComponent(id)}` : `/machines/${encodeURIComponent(id)}`;
  return (
    <div className="mx-auto max-w-[1400px]">
      <style>{PRINT_CSS}</style>
      <div data-print-hide>
        <Breadcrumbs items={[
          { label: "Plants", href: "/plants" },
          { label: report.data ? report.data.cover.scope_name : scope === "plant" ? "Plant" : "Machine", href: back },
          { label: "Risk report" },
        ]} />
        <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
          <p className="max-w-2xl text-sm text-ink-muted">
            Print this page or save it as PDF to share it. {REPORTS_USE_API ? "Excel and PDF files come from the API." : "Offline mode: built from demo data."}
          </p>
          <div className="flex flex-wrap items-start gap-2">
            <Button variant="primary" className="h-10" disabled={!report.data} onClick={() => window.print()}>Print report</Button>
            {REPORTS_USE_API && <ExportReportButton scope={scope} id={id} printLink={false} />}
          </div>
        </div>
      </div>
      {report.error != null ? <ErrorNotice error={report.error} />
        : !report.data ? <ReportSkeleton />
        : report.data.devices.length === 0 && report.data.summary.machines === 0 ? (
          <EmptyState title="Nothing to report yet"
            body="A risk report lists the devices of this scope by risk. Add a machine and upload its PLC project first."
            action={<ButtonLink href={back} variant="primary">Back to {scope}</ButtonLink>} />
        ) : <ReportView report={report.data} />}
    </div>
  );
}

export default function ReportPage() {
  return <Suspense fallback={<ReportSkeleton />}><ReportPageInner /></Suspense>;
}
