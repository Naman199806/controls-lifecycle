import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { TicketsView } from "@/features/tickets/tickets-view";

export default function TicketsPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}><TicketsView /></Suspense>
    </ErrorBoundary>
  );
}
