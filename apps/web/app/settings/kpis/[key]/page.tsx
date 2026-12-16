"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { KpiPage } from "@/features/kpi-library/kpi-page";

function Inner() {
  const { key } = useParams<{ key: string }>();
  return <KpiPage kpiKey={decodeURIComponent(key)} />;
}

/** /settings/kpis/{key}: one KPI (brief 224). */
export default function KpiSettingsPage() {
  return <ErrorBoundary><Suspense fallback={null}><Inner /></Suspense></ErrorBoundary>;
}
