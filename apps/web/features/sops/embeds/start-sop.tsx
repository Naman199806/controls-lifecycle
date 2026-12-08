"use client";
/**
 * StartSop (brief 108): on the incident and troubleshoot screens, a fault that has an approved SOP gets one button
 * that opens it step by step (the phone view). Shows nothing when the fault has no SOP. Read-only toward the plant.
 */
import { ButtonLink } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { machineSops } from "../api";
import { faultSop, startLabel } from "./logic";

export function StartSop({ machineId, faultCode, className }: { machineId: string; faultCode: string | null | undefined; className?: string }) {
  const code = (faultCode ?? "").trim();
  const got = useLoad(() => (code ? machineSops(machineId, code) : Promise.resolve([])), [machineId, code]);
  const sop = got.data ? faultSop(got.data, code) : null;
  if (!sop) return null;
  return (
    <div className={className} data-start-sop={sop.id}>
      <ButtonLink href={sop.phone_href} variant="primary" size="sm" className="h-10 md:h-8">{startLabel(sop)}</ButtonLink>
      <p className="mt-1 text-xs text-ink-muted">Approved for {sop.fault_code} · version {sop.version}. Lock out before hands-on work.</p>
    </div>
  );
}
