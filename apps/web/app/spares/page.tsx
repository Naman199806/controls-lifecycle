"use client";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { SparesTabs } from "@/features/spares/spares-tabs";

/**
 * /spares. Default tab is the buy list (`?plant=<id>` picks the plant; in mock mode `?mock=empty|error|loading` shows the
 * other list states). `?tab=coverage|parts|stock|low|reserved` shows spares for each line; `?tab=reserved&order=WO-1048`
 * opens the reservations for that work order.
 */
export default function SparesPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}>
        <SparesTabs />
      </Suspense>
    </ErrorBoundary>
  );
}
