"use client";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, PageHeader, cx } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { createReport, getIncidentHeader, getReport, listReports } from "@/features/problem-reports/api";
import { KIND_LABEL, STATUS_LABEL } from "@/features/problem-reports/logic";
import { ReportView } from "@/features/problem-reports/report-view";
import { StartReport } from "@/features/problem-reports/start-report";
import type { ProblemReport } from "@/features/problem-reports/types";
import { API_CONFIGURED } from "@/lib/api";

function IncidentReportInner() {
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const router = useRouter();
  const wanted = search.get("id");
  const head = useLoad(() => getIncidentHeader(id), [id]);
  const list = useLoad(() => listReports(id), [id]);
  const [loaded, setLoaded] = useState<{ id: string; report: ProblemReport | null; error: unknown } | null>(null);

  const listed = list.data ?? null;
  const pick = wanted ?? (listed && listed.length > 0 ? (listed.find((r) => r.kind === "8d") ?? listed[0]).id : null);
  useEffect(() => {
    if (!pick) return;
    let live = true;
    getReport(pick).then((r) => { if (live) setLoaded({ id: pick, report: r, error: null }); },
      (e) => { if (live) setLoaded({ id: pick, report: null, error: e }); });
    return () => { live = false; };
  }, [pick]);
  const current = pick && loaded?.id === pick ? loaded.report : null;
  const loadError = pick && loaded?.id === pick ? loaded.error : null;
  const setCurrent = (r: ProblemReport) => setLoaded({ id: pick ?? r.id, report: r, error: null });
  const setLoadError = (e: unknown) => setLoaded({ id: pick ?? "", report: null, error: e });

  function open(r: ProblemReport) {
    setLoaded({ id: r.id, report: r, error: null });
    list.reload();
    router.replace(`/incidents/${encodeURIComponent(id)}/report?id=${encodeURIComponent(r.id)}`);
  }

  if (head.error != null) return <ErrorNotice error={head.error} />;
  if (!head.data) return <SkeletonRows rows={6} label="Loading incident" />;
  const inc = head.data;
  const incHref = `/incidents/${encodeURIComponent(inc.id)}`;
  const showStart = listed !== null && (listed.length === 0 || search.get("new") === "1");
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[
        ...(inc.line_id ? [{ label: inc.line_name ?? "Line", href: `/lines/${encodeURIComponent(inc.line_id)}` }] : []),
        ...(inc.machine_id ? [{ label: inc.machine_name ?? "Machine", href: `/machines/${encodeURIComponent(inc.machine_id)}` }] : []),
        { label: inc.title, href: incHref },
        { label: "Problem-solving report" },
      ]} />
      <PageHeader eyebrow={[inc.machine_name, inc.fault_code && `Fault ${inc.fault_code}`].filter(Boolean).join(" · ") || "Incident"}
        title="Problem-solving report"
        description="3D for quick containment reporting, 8D for customer or recurring issues. AI drafts from the incident timeline and cites the log; you edit everything; fixed rules check the report before review; a person approves."
        actions={!API_CONFIGURED ? <Badge tone="info">Sample data</Badge> : undefined} />
      {list.error != null ? <ErrorNotice error={list.error} /> : listed === null ? <SkeletonRows rows={6} label="Loading reports" /> : (
        <div className="space-y-4">
          {listed.length > 0 && (
            <nav aria-label="Reports of this incident" className="flex flex-wrap gap-2">
              {listed.map((r) => (
                <button key={r.id} type="button" onClick={() => open(r)}
                  className={cx("inline-flex h-10 items-center gap-2 rounded-md border px-3 text-sm md:h-9",
                    current && (current.id === r.id || current.id.startsWith(`${r.id}~`)) ? "border-accent bg-accent-soft text-ink" : "border-line bg-surface text-ink-muted hover:text-ink")}>
                  <span className="font-semibold">{KIND_LABEL[r.kind]}</span>
                  <span className="text-xs">{STATUS_LABEL[r.status]} · v{r.version}</span>
                </button>
              ))}
              {listed.length < 2 && (
                <button type="button" onClick={() => router.replace(`${incHref}/report?new=1`)}
                  className="inline-flex h-10 items-center rounded-md border border-dashed border-line-strong px-3 text-sm text-ink-muted hover:text-ink md:h-9">
                  Start another report
                </button>
              )}
            </nav>
          )}
          {showStart && <StartReport incidentId={inc.id} existing={listed.map((r) => r.kind)} onCreated={open} />}
          {!showStart && loadError != null && <ErrorNotice error={loadError} />}
          {!showStart && !loadError && pick && !current && <SkeletonRows rows={8} label="Loading report" />}
          {!showStart && current && (
            <ReportView report={current} onChange={(r) => setCurrent(r)}
              onStartEightD={listed.some((r) => r.kind === "8d") ? undefined
                : () => { createReport(inc.id, "8d", true).then(open, (e) => setLoadError(e)); }} />
          )}
        </div>
      )}
    </div>
  );
}

export default function IncidentReportPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><IncidentReportInner /></Suspense>;
}
