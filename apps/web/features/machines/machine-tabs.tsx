"use client";
/**
 * MachineTabs: the machine hub's navigation on every machine page (brief 103). Six sections (Overview ·
 * Performance · Maintenance · Troubleshoot · Parts · Docs; brief 104), pills for the active one. Count badges where cheap:
 * fault codes waiting for review (Troubleshoot › Ask) and flagged process parameters (Performance › Process). Each
 * count is best effort; a failed count just shows no badge.
 */
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { SectionNav } from "@/components/ui/section-nav";
import { machineHubLinks } from "./hub-links";
import { HubLinks } from "./hub-links-view";
import { activeMachineSection, badgeText, machineSections, type MachineSectionKey, type MachineSubKey } from "./tabs";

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
  return { troubleshoot: pending, ask: pending, performance: flagged, process: flagged };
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
  const overview = active?.section === "overview";
  const nav = <SectionNav label="Machine sections" sections={machineSections(machineId, lineId)} active={active} badges={badges} className={overview ? "mb-3" : undefined} />;
  if (!overview) return nav;
  // The machine overview also links to the line's onboarding, the floor app and QR labels (briefs 107, 110).
  return <>{nav}<div className="mb-5"><HubLinks label="Machine shortcuts" links={machineHubLinks(machineId, lineId)} /></div></>;
}
