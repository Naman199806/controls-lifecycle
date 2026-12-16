"use client";
/** /plant: your current plant's hub (brief 234). */
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { ButtonLink, EmptyState } from "@/components/ui/primitives";
import { getHub } from "@/features/plant-hub/api";
import { plantHref } from "@/features/plant-hub/logic";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

export default function CurrentPlantPage() {
  const router = useRouter();
  const { data, error } = useLoad(() => getHub(), []);
  const current = data?.current_plant_id;
  useEffect(() => { if (current) router.replace(plantHref(current)); }, [router, current]);
  if (error != null) return <ErrorNotice error={error} />;
  if (data && !current) return <EmptyState title="No plants yet" body="Add your first plant, then its lines." action={<ButtonLink href="/plants">Add a plant</ButtonLink>} />;
  return <SkeletonRows rows={4} label="Opening your plant" />;
}
