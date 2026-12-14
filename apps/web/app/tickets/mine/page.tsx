import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { MyPhone } from "@/features/teams/my-phone";

export default function MinePage() {
  return <ErrorBoundary><Suspense fallback={null}><MyPhone /></Suspense></ErrorBoundary>;
}
