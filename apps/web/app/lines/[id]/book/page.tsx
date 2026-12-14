"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { LineTabs } from "@/features/lines/line-tabs";
import { BookPageView } from "@/features/line-book/page-view";

function Inner() {
  const { id } = useParams<{ id: string }>();
  return <><LineTabs lineId={id} /><BookPageView source={{ kind: "line", id }} /></>;
}

/** The line's book page (brief 202), made from the line template on first open. */
export default function LineBookRoute() {
  return <ErrorBoundary><Suspense fallback={null}><Inner /></Suspense></ErrorBoundary>;
}
