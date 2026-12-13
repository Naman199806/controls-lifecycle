import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { NewOrderView } from "@/features/work-orders/new-order-view";

export default function NewWorkOrderPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}><NewOrderView /></Suspense>
    </ErrorBoundary>
  );
}
