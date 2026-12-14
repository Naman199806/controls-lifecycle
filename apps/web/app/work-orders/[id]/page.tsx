"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { RedirectToTickets } from "@/features/tickets/redirect";

function Go() {
  const { id } = useParams<{ id: string }>();
  return <RedirectToTickets path={`/tickets/${encodeURIComponent(decodeURIComponent(id))}`} />;
}

/** Same id, so every old link keeps working. */
export default function WorkOrderPage() {
  return <Suspense fallback={null}><Go /></Suspense>;
}
