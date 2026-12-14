"use client";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { BookHome } from "@/features/line-book/book-home";

/** /book: the plant's line book (brief 202). `?plant=<id>` picks the plant, `?tab=approvals|settings` the tab. */
export default function BookIndexPage() {
  return <ErrorBoundary><Suspense fallback={null}><BookHome /></Suspense></ErrorBoundary>;
}
