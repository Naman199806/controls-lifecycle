"use client";
/** /me (brief 232): one place for my own things. The tabs render the existing pages; nothing is copied. */
import { Suspense } from "react";
import GoalsRoute from "@/app/goals/page";
import MyWorkPage from "@/app/my-work/page";
import WelcomePage from "@/app/welcome/page";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import AlertsPage from "@/features/alerts-mobile/alerts-page";
import { ContributionTab } from "@/features/me-hub/contribution-tab";
import { Development } from "@/features/me-hub/development";
import { MeHub } from "@/features/me-hub/me-hub";
import { Overview } from "@/features/me-hub/overview";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { MentionsCard } from "@/features/ticket-views/mentions-card";
import { PageSkeleton } from "@/components/ui/skeleton";
import { ScorecardPage } from "@/features/scorecard/scorecard-page";

export default function MePage() {
  return (
    <Suspense fallback={<PageSkeleton shape="tiles" heading />}>
      <ErrorBoundary>
        <MeHub tabs={{
          overview: <Overview />,
          work: <MyWorkPage />,
          scorecard: <ScorecardPage />,
          contribution: <ContributionTab />,
          goals: <><Development /><GoalsRoute /></>,
          alerts: <div className="space-y-4"><MentionsCard /><AlertsPage /></div>,
          setup: <WelcomePage />,
        }} />
      </ErrorBoundary>
    </Suspense>
  );
}
