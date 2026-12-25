"use client";
/** Brief 335: a member without a job has floor work only, and is told who can give them one. */
import { listMembers } from "@/features/tenants/api";
import { useTenant } from "@/features/tenants/tenant-provider";
import { useLoad } from "@/features/plants/use-load";
import { needsJob, whoGivesJobs } from "./jobs";
import { usePersona } from "./persona-provider";

function Notice({ tenantId }: { tenantId: string }) {
  const members = useLoad(() => listMembers(tenantId).catch(() => []), [tenantId]);
  if (!members.data) return null;
  return (
    <p data-no-job role="status" className="mb-4 rounded-lg border border-line bg-surface px-4 py-3 text-sm text-ink">
      <span className="font-semibold">You have floor work only:</span> tickets, stops, notes and handovers.{" "}
      {whoGivesJobs(members.data)} can give you a job in Settings › Team.
    </p>
  );
}

export function NoJobNotice() {
  const { profile } = usePersona();
  const { active } = useTenant();
  return needsJob(profile) && active ? <Notice tenantId={active.id} /> : null;
}
