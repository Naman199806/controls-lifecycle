"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { GuestView } from "@/features/teams/guest-view";

function Guest() {
  const { token } = useParams<{ token: string }>();
  return <GuestView token={decodeURIComponent(token)} />;
}

export default function GuestPage() {
  return <ErrorBoundary><Suspense fallback={null}><Guest /></Suspense></ErrorBoundary>;
}
