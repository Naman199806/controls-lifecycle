"use client";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { LibraryPage } from "@/features/kpi-library/library-page";

/** /settings/kpis: the KPI library (brief 224). `?dept=<key>` picks the department. */
export default function KpiLibrarySettingsPage() {
  return <ErrorBoundary><Suspense fallback={null}><LibraryPage /></Suspense></ErrorBoundary>;
}
