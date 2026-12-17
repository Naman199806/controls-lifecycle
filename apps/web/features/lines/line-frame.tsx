"use client";
/**
 * Frame for the tidy line tabs (brief 143): loads the line, its plant and machines once, then renders the page in
 * the standard order (question header, tabs, answer, key numbers, main list, details). Read-only.
 */
import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { getLine, getPlant, listMachines } from "@/features/plants/api";
import { PageSkeleton } from "@/components/ui/skeleton";
import { useLoad } from "@/features/plants/use-load";
import type { Line, Machine, Plant } from "@/lib/types";

export interface LineCtx { line: Line; plant: Plant; machines: Machine[] | null; machinesError: unknown; reloadMachines: () => void }

export function LineFrame({ children }: { children: (ctx: LineCtx) => ReactNode }) {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const machines = useLoad(() => listMachines(id), [id]);
  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <PageSkeleton shape="detail" label="Loading line" heading />;
  return (
    <div className="mx-auto max-w-[1400px]">
      {children({ ...ctx.data, machines: machines.data ?? null, machinesError: machines.error, reloadMachines: machines.reload })}
    </div>
  );
}
