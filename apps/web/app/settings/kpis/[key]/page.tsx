"use client";
import { use } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { KpiPage } from "@/features/kpi-library/kpi-page";

/** /settings/kpis/{key}: one KPI (brief 224). */
export default function KpiSettingsPage({ params }: { params: Promise<{ key: string }> }) {
  const { key } = use(params);
  return <ErrorBoundary><KpiPage kpiKey={decodeURIComponent(key)} /></ErrorBoundary>;
}
