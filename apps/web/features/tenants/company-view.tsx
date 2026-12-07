"use client";
import { Badge, Card, CardHeader, EmptyState, Skeleton } from "@/components/ui/primitives";
import { CopyField } from "./settings-ui";
import { useTenant } from "./tenant-provider";

/** Read-only company details from the tenant list we already load (no extra API call). */
export function CompanyView() {
  const { active, tenants } = useTenant();
  if (!active) {
    return tenants === null ? (
      <Card className="space-y-3 px-4 py-4" aria-busy="true"><Skeleton className="h-4 w-1/3" /><Skeleton className="h-9 w-full" /><Skeleton className="h-9 w-full" /></Card>
    ) : (
      <EmptyState title="You are not in a company yet" body="Create a company or accept an invite link to see its details here." />
    );
  }
  return (
    <Card>
      <CardHeader title="Company" subtitle="Read-only. Contact support to rename a company."
        actions={<Badge tone="neutral">Your role: <span className="ml-1 capitalize">{active.role}</span></Badge>} />
      <dl className="grid gap-4 px-4 py-4">
        <div>
          <dt className="mb-1 text-xs font-medium text-ink">Company name</dt>
          <dd><CopyField label="Company name" value={active.name} mono={false} /></dd>
        </div>
        <div>
          <dt className="mb-1 text-xs font-medium text-ink">Company ID</dt>
          <dd>
            <CopyField label="Company ID" value={active.id} />
            <p className="mt-1 text-xs text-ink-faint">Quote this ID when you contact support, or set it as X-Tenant-ID when calling the API with a user token.</p>
          </dd>
        </div>
      </dl>
    </Card>
  );
}
