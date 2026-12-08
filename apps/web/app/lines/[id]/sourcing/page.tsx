"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { PageHeader } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { LineSourcingPanel } from "@/features/sourcing/line-sourcing";

function Inner() {
  const { id } = useParams<{ id: string }>();
  return (
    <>
      <PageHeader title="Sourcing" description="Quote requests and decisions for this line's parts. We never place orders: the buyer sends and decides." />
      <LineTabs lineId={id} />
      <LineSourcingPanel lineId={id} />
    </>
  );
}

export default function Page() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
