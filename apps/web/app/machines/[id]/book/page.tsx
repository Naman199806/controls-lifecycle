"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { BookPageView } from "@/features/line-book/page-view";

function Inner() {
  const { id } = useParams<{ id: string }>();
  return <BookPageView source={{ kind: "machine", id }} />;
}

/** The machine's book page (brief 202), made from the machine template on first open. */
export default function MachineBookRoute() {
  return <ErrorBoundary><Suspense fallback={null}><Inner /></Suspense></ErrorBoundary>;
}
