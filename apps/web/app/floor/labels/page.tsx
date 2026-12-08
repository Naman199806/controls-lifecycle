"use client";
/** /floor/labels → pick a line; /floor/labels?line= → print, revoke and reprint that line's QR labels. */
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { LabelsView, LinePicker } from "@/features/floor/labels-view";

function Inner() {
  const line = useSearchParams().get("line");
  return line ? <LabelsView key={line} lineId={line} /> : <LinePicker />;
}

export default function FloorLabelsPage() {
  return <ErrorBoundary><Suspense fallback={null}><Inner /></Suspense></ErrorBoundary>;
}
