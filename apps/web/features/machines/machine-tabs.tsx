"use client";
/**
 * MachineTabs: the machine's navigation on every machine page (brief 143). Three tabs (Now · Parts and documents ·
 * History), pills under Parts and documents, and a grouped More menu with every other machine page. Count hints
 * where cheap: fault codes waiting for review (More › Ask / fault code) and flagged process parameters
 * (More › Process). Each count is best effort; a failed count just shows nothing.
 */
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { SectionNav } from "@/components/ui/section-nav";
import { activeMachineSection, badgeText, machineMore, machineSections, type MachineSectionKey, type MachineSubKey } from "./tabs";

export type MachineTabCounts = Partial<Record<MachineSectionKey | MachineSubKey, number | null>>;

async function loadCounts(machineId: string): Promise<MachineTabCounts> {
  const [{ countPendingFaultCodes }, { listParameters }] = await Promise.all([
    import("@/features/troubleshoot/api"), import("@/features/process/api"),
  ]);
  const [pending, params] = await Promise.all([
    countPendingFaultCodes(machineId).catch(() => null),
    listParameters(machineId).catch(() => null),
  ]);
  const flagged = params ? params.filter((p) => p.status === "drifting" || p.status === "out_of_spec").length : null;
  return { ask: pending, process: flagged };
}

export function MachineTabs({ machineId, lineId, counts }: { machineId: string; lineId?: string | null; counts?: MachineTabCounts }) {
  const pathname = usePathname() ?? "";
  const active = activeMachineSection(pathname, machineId);
  const [loaded, setLoaded] = useState<{ id: string; counts: MachineTabCounts } | null>(null);
  useEffect(() => {
    let live = true;
    loadCounts(machineId).then((c) => { if (live) setLoaded({ id: machineId, counts: c }); }, () => {});
    return () => { live = false; };
  }, [machineId]);
  const shown: MachineTabCounts = { ...(loaded?.id === machineId ? loaded.counts : {}), ...counts };
  const badges = Object.fromEntries(Object.entries(shown).map(([k, n]) => [k, badgeText(n)]));
  return <SectionNav label="Machine sections" sections={machineSections(machineId, lineId)} active={active} badges={badges} more={machineMore(machineId, lineId)} />;
}
