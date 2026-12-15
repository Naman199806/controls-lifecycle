"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { ChangeView } from "@/features/line-book/change-view";

function Inner() {
  const { changeId } = useParams<{ changeId: string }>();
  return <ChangeView id={changeId} />;
}

export default function BookChangeRoute() {
  return <ErrorBoundary><Suspense fallback={null}><Inner /></Suspense></ErrorBoundary>;
}
