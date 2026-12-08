"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { PageHeader } from "@/components/ui/primitives";
import { LineTabs } from "@/features/lines/line-tabs";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { LineOemPanel } from "@/features/oem/line-oem-panel";

function Inner() {
  const { id } = useParams<{ id: string }>();
  return (
    <>
      <PageHeader title="From the OEM" description="Manuals, fault codes and service bulletins published by the makers of this line's machines." />
      <LineTabs lineId={id} />
      <LineOemPanel lineId={id} />
    </>
  );
}

export default function Page() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
