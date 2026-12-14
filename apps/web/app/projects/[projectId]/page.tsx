"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { ProjectAnywhere } from "@/features/projects/plant-projects";

function Inner() {
  const { projectId } = useParams<{ projectId: string }>();
  return <ProjectAnywhere projectId={projectId} />;
}

/** /projects/<id>: one project, wherever it sits (plant-wide ones, and links from a ticket). */
export default function ProjectAnywherePage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={null}><Inner /></Suspense>
    </ErrorBoundary>
  );
}
