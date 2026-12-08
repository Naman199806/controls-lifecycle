"use client";
/**
 * MachineTabs: the machine hub's tab bar, shared by every machine sub-page (brief 90). Replaces the ad hoc
 * eyebrow links and per-feature copies. Small count badges where they are cheap: fault codes waiting for
 * review (Troubleshoot) and flagged process parameters (Process). Each count is best effort; a failed count
 * just shows no badge.
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { cx } from "@/components/ui/primitives";
import { activeMachineTab, badgeText, machineTabs, type MachineTabKey } from "./tabs";

export type MachineTabCounts = Partial<Record<MachineTabKey, number | null>>;

async function loadCounts(machineId: string): Promise<MachineTabCounts> {
  const [{ countPendingFaultCodes }, { listParameters }] = await Promise.all([
    import("@/features/troubleshoot/api"), import("@/features/process/api"),
  ]);
  const [pending, params] = await Promise.all([
    countPendingFaultCodes(machineId).catch(() => null),
    listParameters(machineId).catch(() => null),
  ]);
  return {
    troubleshoot: pending,
    process: params ? params.filter((p) => p.status === "drifting" || p.status === "out_of_spec").length : null,
  };
}

const TAB = "-mb-px inline-flex h-10 shrink-0 items-center gap-1.5 whitespace-nowrap border-b-2 px-3 text-sm font-medium transition-colors md:h-9";

export function MachineTabs({ machineId, lineId, counts }: { machineId: string; lineId?: string | null; counts?: MachineTabCounts }) {
  const pathname = usePathname() ?? "";
  const active = activeMachineTab(pathname, machineId);
  const [loaded, setLoaded] = useState<{ id: string; counts: MachineTabCounts } | null>(null);
  useEffect(() => {
    let live = true;
    loadCounts(machineId).then((c) => { if (live) setLoaded({ id: machineId, counts: c }); }, () => {});
    return () => { live = false; };
  }, [machineId]);
  const shown = { ...(loaded?.id === machineId ? loaded.counts : {}), ...counts };
  return (
    <nav aria-label="Machine sections" className="mb-5 flex gap-1 overflow-x-auto border-b border-line">
      {machineTabs(machineId, lineId).map((t) => {
        const on = t.key === active;
        const badge = badgeText(shown[t.key]);
        return (
          <Link key={t.key} href={t.href} aria-current={on ? "page" : undefined}
            className={cx(TAB, on ? "border-accent text-ink" : "border-transparent text-ink-muted hover:border-line-strong hover:text-ink")}>
            {t.label}
            {badge && <span className="rounded-full bg-surface-sunken px-1.5 text-xs tabular-nums text-ink-muted" aria-label={`${badge} to look at`}>{badge}</span>}
          </Link>
        );
      })}
    </nav>
  );
}
