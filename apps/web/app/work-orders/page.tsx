import { ErrorBoundary } from "@/components/ui/error-boundary";
import { ImportView } from "@/features/work-orders/import-view";

export default function WorkOrdersPage() {
  return (
    <ErrorBoundary>
      <ImportView />
    </ErrorBoundary>
  );
}
