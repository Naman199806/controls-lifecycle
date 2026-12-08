"use client";
/** /floor: scan a machine's label, see its card, log work (works offline once opened). */
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { FloorApp } from "@/features/floor/floor-app";

export default function FloorPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={<main data-bare-page className="min-h-screen bg-canvas" />}>
        <FloorApp />
      </Suspense>
    </ErrorBoundary>
  );
}
