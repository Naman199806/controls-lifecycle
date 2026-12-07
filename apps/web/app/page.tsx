import { ErrorBoundary } from "@/components/ui/error-boundary";
import { DashboardView } from "@/components/dashboard/dashboard-view";

/** Home: risk dashboard. The file import moved to /upload. */
export default function Page() {
  return (
    <ErrorBoundary>
      <DashboardView />
    </ErrorBoundary>
  );
}
