import Link from "next/link";
import { Card } from "@/components/ui/primitives";
import { StatusBar } from "@/features/risk/status-bar";
import type { PlantSummary } from "./rollup";

function Count({ n, label }: { n: number; label: string }) {
  return (
    <div>
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="text-lg font-semibold tabular-nums text-ink">{n}</dd>
    </div>
  );
}

/** One plant in the plants list: name, site code, line/machine/device counts, risk bar. */
export function PlantCard({ s }: { s: PlantSummary }) {
  const href = `/plants/${encodeURIComponent(s.plant.id)}`;
  return (
    <Card className="group relative flex flex-col gap-3 px-4 py-3 transition-colors hover:border-line-strong">
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="truncate text-sm font-semibold text-ink">
          <Link href={href} className="after:absolute after:inset-0 after:rounded-lg group-hover:text-accent-strong">{s.plant.name}</Link>
        </h2>
        {s.plant.site_code && <span className="font-mono text-xs text-ink-muted">{s.plant.site_code}</span>}
      </div>
      <dl className="grid grid-cols-3 gap-2">
        <Count n={s.lines} label="Lines" />
        <Count n={s.machines} label="Machines" />
        <Count n={s.devices} label="Devices" />
      </dl>
      <StatusBar counts={s.statuses} />
    </Card>
  );
}
