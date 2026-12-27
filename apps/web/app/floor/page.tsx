"use client";
/** /floor: scan a machine's label, see its card, log work (works offline once opened). ?v=tv&l=<line> is the line's
 *  floor TV view in 3D (brief 342). */
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { BarePage } from "@/components/shell/bare-page";
import { Suspense } from "react";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { FloorApp } from "@/features/floor/floor-app";

// Loaded on a TV only: the floor app on a phone does not carry the 3D view.
const TvView = dynamic(() => import("@/features/line-3d/tv-view").then((m) => m.TvView), { ssr: false });

function Pick() {
  const query = useSearchParams();
  const line = query.get("l");
  return query.get("v") === "tv" && line ? <TvView lineId={line} sample={query.get("sample")} /> : <FloorApp />;
}

export default function FloorPage() {
  return (
    <ErrorBoundary>
      <Suspense fallback={<main data-bare-page className="min-h-screen bg-canvas"><BarePage /></main>}>
        <Pick />
      </Suspense>
    </ErrorBoundary>
  );
}
