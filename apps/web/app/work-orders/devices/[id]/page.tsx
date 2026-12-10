"use client";
import { Suspense } from "react";
import { useParams } from "next/navigation";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { PageHeader, Skeleton } from "@/components/ui/primitives";
import { RecordChain } from "@/features/lines/record-chain";
import { getDevice } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { FailureHistory } from "@/features/work-orders/failure-history";

/** Brief 143: Plant › Line › Machine › Component › Work orders, every level a link up (names best effort). */
function Chain() {
  const { id } = useParams<{ id: string }>();
  const device = useLoad(() => getDevice(decodeURIComponent(id)).catch(() => null), [id]);
  const d = device.data;
  return <RecordChain machineId={d?.machine_id ?? null} component={d ? { id: d.id, name: d.device.name } : null}
    tail={[{ label: "Work orders", href: "/work-orders" }, { label: "Device history" }]} />;
}

function DeviceHistory() {
  const { id } = useParams<{ id: string }>();
  return <FailureHistory deviceId={decodeURIComponent(id)} />;
}

/** Standalone failure history for one device, until the device page embeds <FailureHistory /> (integration notes). */
export default function DeviceWorkOrdersPage() {
  return (
    <ErrorBoundary>
      <div className="mx-auto max-w-[1400px] space-y-4">
        <Suspense fallback={null}><Chain /></Suspense>
        <PageHeader title="Device failure history" description="Work orders imported from your CMMS for this device, newest first." />
        <Suspense fallback={<Skeleton className="h-64" />}>
          <DeviceHistory />
        </Suspense>
      </div>
    </ErrorBoundary>
  );
}
