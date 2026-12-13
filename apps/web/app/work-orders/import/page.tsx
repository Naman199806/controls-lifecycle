import { ErrorBoundary } from "@/components/ui/error-boundary";
import { ImportView } from "@/features/work-orders/import-view";

/** The CMMS import (CSV exports from Maximo, SAP PM, Fiix or any CSV). Moved here from /work-orders in brief 179. */
export default function ImportWorkOrdersPage() {
  return (
    <ErrorBoundary>
      <ImportView />
    </ErrorBoundary>
  );
}
