import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { NewTicketView } from "@/features/tickets/new-ticket";

export default function NewTicketPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}><NewTicketView /></Suspense>
    </ErrorBoundary>
  );
}
