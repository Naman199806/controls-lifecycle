"use client";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { GoalsPage } from "@/features/goals/goals-page";

/** /goals: the cascade from company to person (brief 225). */
export default function Page() {
  return <ErrorBoundary><GoalsPage /></ErrorBoundary>;
}
