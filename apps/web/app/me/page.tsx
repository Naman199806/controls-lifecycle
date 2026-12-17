"use client";
/** /me (brief 232): one place for my own things. The tabs render the existing pages; nothing is copied. */
import { Suspense } from "react";
import dynamic from "next/dynamic";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { MeHub } from "@/features/me-hub/me-hub";
import { Overview } from "@/features/me-hub/overview";
import { SkeletonRows } from "@/features/plants/skeleton-list";

// Brief 245: only the tab on screen is loaded; the others come on demand (with the skeleton while they do).
const tabLoading = () => <SkeletonRows rows={6} />;
const GoalsRoute = dynamic(() => import("@/app/goals/page"), { loading: tabLoading });
const MyWorkPage = dynamic(() => import("@/app/my-work/page"), { loading: tabLoading });
const WelcomePage = dynamic(() => import("@/app/welcome/page"), { loading: tabLoading });
const AlertsPage = dynamic(() => import("@/features/alerts-mobile/alerts-page"), { loading: tabLoading });
const ContributionTab = dynamic(() => import("@/features/me-hub/contribution-tab").then((m) => m.ContributionTab), { loading: tabLoading });
const Development = dynamic(() => import("@/features/me-hub/development").then((m) => m.Development), { loading: tabLoading });
const MentionsCard = dynamic(() => import("@/features/ticket-views/mentions-card").then((m) => m.MentionsCard), { loading: tabLoading });
const ScorecardPage = dynamic(() => import("@/features/scorecard/scorecard-page").then((m) => m.ScorecardPage), { loading: tabLoading });

export default function MePage() {
  return (
    <Suspense fallback={<SkeletonRows rows={8} />}>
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
