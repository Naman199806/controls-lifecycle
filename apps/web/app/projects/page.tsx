"use client";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { PlantProjectsPage } from "@/features/projects/plant-projects";

/** /projects: every project of the plant, per line and plant-wide (brief 201). `?plant=<id>` picks the plant. */
export default function ProjectsIndexPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}><PlantProjectsPage /></Suspense>
    </ErrorBoundary>
  );
}
