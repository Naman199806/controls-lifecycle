"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { TeamQueue } from "@/features/teams/team-queue";

function Queue() {
  const { team } = useParams<{ team: string }>();
  return <TeamQueue teamId={decodeURIComponent(team)} />;
}

export default function TeamQueuePage() {
  return <ErrorBoundary><Suspense fallback={null}><Queue /></Suspense></ErrorBoundary>;
}
