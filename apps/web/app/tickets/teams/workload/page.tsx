import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { WorkloadView } from "@/features/teams/workload-view";

export default function WorkloadPage() {
  return <ErrorBoundary><Suspense fallback={null}><WorkloadView /></Suspense></ErrorBoundary>;
}
