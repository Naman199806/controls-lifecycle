"use client";
/** /trust/status/<plant id>: the public status page for one plant (brief 291). It says up, degraded or down and nothing
 *  else: no site names, numbers, versions or reasons. No sign-in. Someone signed in to that plant also sees their own
 *  collector PCs (brief 367), from an authenticated route. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card } from "@/components/ui/primitives";
import { MyPlantPcs } from "@/features/plant-pc/plant-pc-lines";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getPublicStatus } from "./api";
import { PUBLIC_LINE, SITE_LABEL, SITE_TONE } from "./logic";

export function StatusView({ tenantId }: { tenantId: string }) {
  const { data, error } = useLoad(() => getPublicStatus(tenantId), [tenantId]);
  return (
    <div className="mx-auto max-w-xl px-4 py-10">
      <h1 className="text-xl font-semibold text-ink">Live data status</h1>
      <p className="mt-1 text-sm text-ink-muted">Whether live data from your plant is reaching Racklore.</p>
      <div className="mt-5">
        {error ? <ErrorNotice error={error} /> : data ? (
          <Card className="px-5 py-5">
            <div role="status" className="flex items-center gap-3">
              <Badge tone={SITE_TONE[data.status]}>{SITE_LABEL[data.status]}</Badge>
              <span className="text-base font-medium text-ink">{PUBLIC_LINE[data.status]}</span>
            </div>
            <p className="mt-3 text-xs text-ink-faint">Checked {new Date(data.checked_at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })}. Refresh the page to check again.</p>
          </Card>
        ) : <SkeletonRows rows={2} />}
      </div>
      <MyPlantPcs tenantId={tenantId} />
    </div>
  );
}
