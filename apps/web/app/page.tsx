import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { DashboardView } from "@/components/dashboard/dashboard-view";
import { HomeGate } from "@/features/home/home-gate";
import { ResumeWelcome } from "@/features/person-onboarding/resume-banner";
import { PageSkeleton } from "@/components/ui/skeleton";

/** Home (brief 104): the landing page follows the persona. Managers: plant scorecard. Engineers with a line: their
 *  line. Maintenance: My work. Otherwise the risk dashboard. */
export default function Page() {
  return (
    <ErrorBoundary>
      <ResumeWelcome />
      <Suspense fallback={<PageSkeleton shape="cards" heading />}>
        <HomeGate dashboard={<DashboardView />} />
      </Suspense>
    </ErrorBoundary>
  );
}
