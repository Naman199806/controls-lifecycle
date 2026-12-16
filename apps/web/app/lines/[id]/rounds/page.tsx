"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { LineTabs } from "@/features/lines/line-tabs";
import { LineRounds } from "@/features/rounds/line-rounds";

function Inner() {
  const { id } = useParams<{ id: string }>();
  return <><LineTabs lineId={id} /><LineRounds lineId={id} /></>;
}

/** Operator rounds of a line (brief 218): compliance, repeating findings and the round templates. */
export default function LineRoundsRoute() {
  return <ErrorBoundary><Suspense fallback={null}><Inner /></Suspense></ErrorBoundary>;
}
