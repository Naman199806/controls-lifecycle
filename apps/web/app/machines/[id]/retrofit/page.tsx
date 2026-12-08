"use client";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { RetrofitView } from "@/features/retrofit/retrofit-view";

function RetrofitPageInner() {
  const { id } = useParams<{ id: string }>();
  const mock = useSearchParams().get("mock");
  return <RetrofitView machineId={id} mock={mock} />;
}

export default function MachineRetrofitPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><RetrofitPageInner /></Suspense>;
}
