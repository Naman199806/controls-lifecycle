import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { TicketsView } from "@/features/tickets/tickets-view";

/** Work orders are tickets of kind "Work order" (brief 195). This stays the Maintenance entry in the sidebar: the same list, work orders only. */
export default function WorkOrdersPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}><TicketsView scope={{ kind: "work_order", title: "Work orders" }} /></Suspense>
    </ErrorBoundary>
  );
}
