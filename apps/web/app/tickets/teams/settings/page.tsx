import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { TeamsSettings } from "@/features/teams/teams-settings";

export default function TeamsSettingsPage() {
  return <ErrorBoundary><Suspense fallback={null}><TeamsSettings /></Suspense></ErrorBoundary>;
}
