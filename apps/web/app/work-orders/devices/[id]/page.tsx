"use client";
import { Suspense } from "react";
import { useParams } from "next/navigation";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { PageHeader, Skeleton } from "@/components/ui/primitives";
import { FailureHistory } from "@/features/work-orders/failure-history";

function DeviceHistory() {
  const { id } = useParams<{ id: string }>();
  return <FailureHistory deviceId={decodeURIComponent(id)} />;
}

/** Standalone failure history for one device, until the device page embeds <FailureHistory /> (integration notes). */
export default function DeviceWorkOrdersPage() {
  return (
    <ErrorBoundary>
      <div className="mx-auto max-w-[1400px] space-y-4">
        <Breadcrumbs items={[{ label: "Work orders", href: "/work-orders" }, { label: "Device history" }]} />
        <PageHeader title="Device failure history" description="Work orders imported from your CMMS for this device, newest first." />
        <Suspense fallback={<Skeleton className="h-64" />}>
          <DeviceHistory />
        </Suspense>
      </div>
    </ErrorBoundary>
  );
}
