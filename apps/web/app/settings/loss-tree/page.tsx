"use client";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { LossTreePage } from "@/features/loss-tree/loss-tree-page";

/** /settings/loss-tree: the plant's loss tree and fault-code map (brief 213). `?plant=<id>` picks the plant, `?tab=faults|changes` the tab. */
export default function LossTreeSettingsPage() {
  return <ErrorBoundary><Suspense fallback={null}><LossTreePage /></Suspense></ErrorBoundary>;
}
