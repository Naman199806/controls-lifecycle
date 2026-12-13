"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { OrderDetail } from "@/features/work-orders/order-detail";

function Detail() {
  const { id } = useParams<{ id: string }>();
  return <OrderDetail id={decodeURIComponent(id)} />;
}

export default function WorkOrderPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}><Detail /></Suspense>
    </ErrorBoundary>
  );
}
