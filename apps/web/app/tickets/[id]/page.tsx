"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { TicketPage } from "@/features/tickets/ticket-page";

function Detail() {
  const { id } = useParams<{ id: string }>();
  return <TicketPage id={decodeURIComponent(id)} />;
}

export default function TicketRoute() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}><Detail /></Suspense>
    </ErrorBoundary>
  );
}
