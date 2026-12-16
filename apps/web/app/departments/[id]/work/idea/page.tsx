"use client";
/** The 3-tap improvement idea form for a floor phone (brief 227). Ideas always go to continuous improvement. */
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { IdeaForm } from "@/features/department-work/department-queue";

export default function IdeaPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}><IdeaForm /></Suspense>
    </ErrorBoundary>
  );
}
