"use client";
/** Plant › Sharing (brief 104): what the company shares with its OEMs (opt in per OEM, revoke any time). */
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageHeader } from "@/components/ui/primitives";
import { PlantTabs } from "@/features/lines/plant-tabs";
import { PlantSharingPanel } from "@/features/oem/plant-sharing-panel";
import { getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

function Inner() {
  const { id } = useParams<{ id: string }>();
  const plant = useLoad(() => getPlant(id), [id]);
  if (plant.error != null) return <ErrorNotice error={plant.error} />;
  if (!plant.data) return <SkeletonRows rows={4} label="Loading plant" />;
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader eyebrow={plant.data.name} title="Sharing with OEMs"
        description="Choose what field data each OEM may see: counts and rates only, never names, files or programs. Revoke any time." />
      <PlantTabs plantId={plant.data.id} />
      <PlantSharingPanel />
    </div>
  );
}

export default function PlantSharingPage() {
  return <Suspense fallback={<SkeletonRows rows={4} />}><Inner /></Suspense>;
}
