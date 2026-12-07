import { Stat } from "@/components/ui/primitives";
import type { StatusCounts } from "@/features/risk/lifecycle";

/** Stat row for plant and line pages. EOL and Discontinued use the danger tone only when non-zero. */
export function HierarchyStats({ items, statuses }: { items: { label: string; value: number }[]; statuses: StatusCounts }) {
  return (
    <div className="grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-5">
      {items.map((i) => <Stat key={i.label} label={i.label} value={i.value} />)}
      <Stat label="End of Life" value={statuses.end_of_life} tone={statuses.end_of_life ? "accent" : undefined} />
      <Stat label="Discontinued" value={statuses.discontinued} tone={statuses.discontinued ? "danger" : undefined} />
    </div>
  );
}
