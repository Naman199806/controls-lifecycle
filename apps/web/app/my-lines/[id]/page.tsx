"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { OwnerView } from "@/features/my-lines/owner-page";
import { SkeletonRows } from "@/features/plants/skeleton-list";

/** /my-lines/<line>: the Owner tab (brief 233). The id is request data, so it is read inside Suspense. */
function Owner() {
  const { id } = useParams<{ id: string }>();
  return <OwnerView key={id} lineId={id} />;
}

export default function MyLinePage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Owner /></Suspense>;
}
