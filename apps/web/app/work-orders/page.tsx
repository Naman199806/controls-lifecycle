import { ErrorBoundary } from "@/components/ui/error-boundary";
import { OrdersView } from "@/features/work-orders/orders-view";

export default function WorkOrdersPage() {
  return (
    <ErrorBoundary>
      <OrdersView />
    </ErrorBoundary>
  );
}
