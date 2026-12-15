"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { BookPageView } from "@/features/line-book/page-view";

function Inner() {
  const { pageId } = useParams<{ pageId: string }>();
  return <BookPageView source={{ kind: "page", id: pageId }} />;
}

export default function BookPageRoute() {
  return <ErrorBoundary><Suspense fallback={null}><Inner /></Suspense></ErrorBoundary>;
}
