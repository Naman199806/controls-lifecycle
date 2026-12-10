"use client";
/** Machine › Now (brief 143): status, stops over 30 days, open work and answers about this machine. Its devices,
 *  risk and the replacement check are on Parts and documents › PLC program (`./devices`). */
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { MachineNowPage } from "@/features/machines/now-view";
import { getLine, getMachine } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

function MachinePageInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const machine = await getMachine(id);
    return { machine, line: await getLine(machine.line_id) };
  }, [id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={8} label="Loading machine" />;
  return <div className="mx-auto max-w-[1400px]"><MachineNowPage machine={ctx.data.machine} line={ctx.data.line} /></div>;
}

export default function MachinePage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><MachinePageInner /></Suspense>;
}
