"use client";
/**
 * RecordChain (brief 143): the breadcrumb on a record page (a stop, a work order, a part) that is not under a line
 * or machine URL: Plant › Line › Machine › Component › record, every level a link up. Names load best effort; while
 * they load (or if they fail) the record's own crumbs still show.
 */
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { getLine, getMachine, getPlant } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { chainCrumbs, type Crumb } from "./chain";

export function RecordChain({ lineId, machineId, component, tail }: {
  lineId?: string | null; machineId?: string | null; component?: { id: string; name: string } | null; tail: Crumb[];
}) {
  const chain = useLoad(async () => {
    const machine = machineId ? await getMachine(machineId).catch(() => null) : null;
    const lid = machine?.line_id ?? lineId ?? null;
    const line = lid ? await getLine(lid).catch(() => null) : null;
    const plant = line ? await getPlant(line.plant_id).catch(() => null) : null;
    return { plant, line, machine };
  }, [lineId, machineId]);
  return <Breadcrumbs items={chainCrumbs({ ...(chain.data ?? {}), component }, tail)} />;
}
