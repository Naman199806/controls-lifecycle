"use client";
/** /plant: your current plant's hub (brief 234). */
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { getHub } from "@/features/plant-hub/api";
import { plantHref } from "@/features/plant-hub/logic";
import { PageSkeleton } from "@/components/ui/skeleton";
import { NextStep } from "@/features/empty-states";
import { useLoad } from "@/features/plants/use-load";

export default function CurrentPlantPage() {
  const router = useRouter();
  const { data, error } = useLoad(() => getHub(), []);
  const current = data?.current_plant_id;
  useEffect(() => { if (current) router.replace(plantHref(current)); }, [router, current]);
  if (error != null) return <ErrorNotice error={error} />;
  if (data && !current) return <NextStep step="connectLine" title="No plants yet" why="The plant page adds up its lines: losses, goals and who is stretched." />;
  return <PageSkeleton shape="detail" label="Opening your plant" heading />;
}
