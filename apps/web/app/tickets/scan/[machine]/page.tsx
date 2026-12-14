"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { ScanView } from "@/features/teams/scan-view";

function Scan() {
  const { machine } = useParams<{ machine: string }>();
  return <ScanView machineId={decodeURIComponent(machine)} />;
}

export default function ScanPage() {
  return <ErrorBoundary><Suspense fallback={null}><Scan /></Suspense></ErrorBoundary>;
}
