"use client";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { PageHeader } from "@/components/ui/primitives";
import { SchedulesView } from "@/features/report-schedules/schedules-view";

/** /reports/schedules: reports that send themselves (brief 244). */
export default function Page() {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Report schedules" description="The same pack every Monday or every month, in your inbox or in Teams or Slack, with only what you can open." />
      <ErrorBoundary><SchedulesView /></ErrorBoundary>
    </div>
  );
}
