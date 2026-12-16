"use client";
/** Usage PM outside the PM page (brief 217): what needs attention on the maintenance home, and one machine's
 *  forecast on its Now page. Both say nothing when there is nothing to say. */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { listUsagePlans } from "./api";
import { byUrgency, needsAttention, STATE_LABEL, STATE_TONE } from "./logic";

export function UsageDue({ machineId }: { machineId?: string }) {
  const data = useLoad(() => listUsagePlans(machineId), [machineId]);
  if (data.error != null) return <ErrorNotice error={data.error} />;
  const plans = byUrgency((data.data ?? []).filter((p) => machineId != null || needsAttention(p)));
  if (plans.length === 0) return null;
  const title = machineId ? "Maintenance by usage" : "PM due by usage";
  return (
    <Card aria-label={title} data-usage-due>
      <CardHeader title={title} />
      <ul className="divide-y divide-line">
        {plans.slice(0, 20).map((p) => (
          <li key={p.id} className="flex flex-wrap items-center gap-2 px-4 py-2.5">
            <Badge tone={STATE_TONE[p.state]}>{STATE_LABEL[p.state]}</Badge>
            <Link href={`/machines/${encodeURIComponent(p.machine_id)}/pm`} className="text-sm font-medium text-ink hover:underline">
              {p.title}{machineId ? "" : ` · ${p.machine_name}`}
            </Link>
            <span className="text-sm text-ink-muted">{p.forecast}</span>
            {p.check_this.length > 0 && <Badge tone="accent">Check this</Badge>}
          </li>
        ))}
      </ul>
    </Card>
  );
}
