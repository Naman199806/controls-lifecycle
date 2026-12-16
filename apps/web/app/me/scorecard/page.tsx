"use client";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { ScorecardPage } from "@/features/scorecard/scorecard-page";

/** /me/scorecard: my goals, KPIs, projects, overdue tickets and what changed (brief 225). */
export default function Page() {
  return <ErrorBoundary><ScorecardPage /></ErrorBoundary>;
}
