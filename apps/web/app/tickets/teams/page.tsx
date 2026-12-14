import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { TeamsIndex } from "@/features/teams/teams-index";

export default function TeamsPage() {
  return <ErrorBoundary><Suspense fallback={null}><TeamsIndex /></Suspense></ErrorBoundary>;
}
