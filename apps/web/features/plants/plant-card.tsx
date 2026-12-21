import Link from "next/link";
import { Card, StatusPill } from "@/components/ui/primitives";
import { StatusBar } from "@/features/risk/status-bar";
import { MachineCard } from "@/features/machine-card";
import { CategoryIcon } from "./category-icon";
import { categoryLabel } from "./equipment";
import type { PlantSummary } from "./rollup";

/** Machines listed on a plant card; the rest are on the plant page. */
const MAX_MACHINE_LINKS = 4;

function Count({ n, label }: { n: number; label: string }) {
  return (
    <div>
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="text-lg font-semibold tabular-nums text-ink">{n}</dd>
    </div>
  );
}

/** One plant in the plants list: name, site code, line/machine/device counts, risk bar, machine links. */
export function PlantCard({ s }: { s: PlantSummary }) {
  const href = `/plants/${encodeURIComponent(s.plant.id)}`;
  const shown = s.machineLinks.slice(0, MAX_MACHINE_LINKS);
  const more = s.machineLinks.length - shown.length;
  return (
    <Card className="flex flex-col gap-3 px-4 py-3 transition-colors hover:border-line-strong">
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="truncate text-sm font-semibold text-ink">
          <Link href={href} className="hover:text-accent-strong hover:underline">{s.plant.name}</Link>
        </h2>
        {s.plant.site_code && <span className="font-mono text-xs text-ink-muted">{s.plant.site_code}</span>}
      </div>
      <dl className="grid grid-cols-3 gap-2">
        <Count n={s.lines} label="Lines" />
        <Count n={s.machines} label="Machines" />
        <Count n={s.devices} label="Devices" />
      </dl>
      <StatusBar counts={s.statuses} />
      {shown.length > 0 ? (
        <ul aria-label={`Machines in ${s.plant.name}`} className="-mx-1 divide-y divide-line border-t border-line pt-1">
          {shown.map((m) => (
            <li key={m.id} id={`plant-machine-${m.id}`} className="flex items-center gap-1">
              <Link href={`/machines/${encodeURIComponent(m.id)}`}
                className="min-w-0 flex-1 flex min-h-10 items-center justify-between gap-2 rounded-md px-1 text-sm text-ink hover:bg-surface-sunken hover:text-accent-strong">
                <span className="flex min-w-0 items-center gap-2">
                  {m.category && <span className="text-ink-muted" title={categoryLabel(m.category)}><CategoryIcon category={m.category} /><span className="sr-only">{categoryLabel(m.category)}: </span></span>}
                  <span className="truncate font-medium">{m.name}</span>
                </span>
                <span className="flex shrink-0 items-center gap-2">
                  <span className="text-xs tabular-nums text-ink-muted">{m.devices === 0 && m.category && m.category !== "plc_cell" ? null : `${m.devices} ${m.devices === 1 ? "device" : "devices"}`}</span>
                  {m.worst && <StatusPill status={m.worst} />}
                </span>
              </Link>
              <MachineCard machineId={m.id} name={m.name} anchor={() => document.getElementById(`plant-machine-${m.id}`)}
                className="shrink-0 rounded-md px-2 py-2 text-xs text-ink-muted hover:bg-surface-sunken hover:text-ink">
                Card
              </MachineCard>
            </li>
          ))}
          {more > 0 && (
            <li><Link href={href} className="flex min-h-10 items-center px-1 text-xs text-ink-muted hover:text-ink hover:underline">{more} more on the plant page</Link></li>
          )}
        </ul>
      ) : (
        <p className="border-t border-line pt-2 text-xs text-ink-muted">No machines yet. <Link href={href} className="underline underline-offset-2 hover:text-ink">Open the plant</Link> to add one.</p>
      )}
    </Card>
  );
}
