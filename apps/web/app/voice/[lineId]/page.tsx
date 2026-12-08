"use client";
/** Voice mode for one line (brief 96): phone-first, full screen, push to talk. */
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { getLine, getPlant, listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { VoiceView } from "@/features/voice/voice-view";

function VoiceLineInner() {
  const { lineId } = useParams<{ lineId: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(lineId);
    const [plant, machines] = await Promise.all([getPlant(line.plant_id), listMachines(line.id)]);
    return { line, plant, machines };
  }, [lineId]);

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={5} label="Loading line" />;
  const { line, plant, machines } = ctx.data;
  return (
    <div className="mx-auto max-w-2xl">
      <VoiceView lineId={line.id} lineName={line.name} plantName={plant.name} machines={machines} />
    </div>
  );
}

export default function VoiceLinePage() {
  return <Suspense fallback={<SkeletonRows rows={5} />}><VoiceLineInner /></Suspense>;
}
