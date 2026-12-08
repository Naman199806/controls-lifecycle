"use client";
/**
 * Old URLs keep working (brief 104): a line page linked with `?machine=` for something that now lives on the
 * machine (PM plan, machine KPIs, LOTO records) replaces the URL with the machine page. Returns true while
 * redirecting, so the page can show a skeleton instead of the line view.
 */
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect } from "react";

export function useMachineRedirect(segment: "performance" | "pm" | "loto"): boolean {
  const search = useSearchParams();
  const router = useRouter();
  const machine = search?.get("machine") ?? null;
  useEffect(() => {
    if (machine) router.replace(`/machines/${encodeURIComponent(machine)}/${segment}`);
  }, [machine, segment, router]);
  return !!machine;
}
