import type { ReactNode } from "react";
import { cx } from "@/components/ui/primitives";
import { CATEGORY_GROUP, categoryLabel, type CategoryGroup, type MachineCategory } from "./equipment";

/** Simple 16px line icons, one per category group. Decorative: the label always carries the meaning. */
const PATHS: Record<CategoryGroup, ReactNode> = {
  // chip: PLC / controls
  controls: <><rect x="4" y="4" width="8" height="8" rx="1" /><path d="M6 2v2M10 2v2M6 12v2M10 12v2M2 6h2M2 10h2M12 6h2M12 10h2" /></>,
  // articulated arm on a base
  robot: <><path d="M3 14h6M6 14v-3l3-4 3 1" /><circle cx="6" cy="11" r="1" /><circle cx="9" cy="7" r="1" /><path d="M12 8l1.5-2M12 8l2 .5" /></>,
  // tank with a gauge: compressors, pumps, utilities
  utilities: <><rect x="2" y="6" width="9" height="6" rx="3" /><circle cx="12.5" cy="4" r="1.8" /><path d="M12.5 5.8V7M4 12v2M9 12v2" /></>,
  // gear: production machines
  production: <><circle cx="8" cy="8" r="2" /><path d="M8 2v2M8 12v2M2 8h2M12 8h2M3.8 3.8l1.4 1.4M10.8 10.8l1.4 1.4M3.8 12.2l1.4-1.4M10.8 5.2l1.4-1.4" /></>,
  // wrench: power tools and fastening
  tools: <path d="M10.5 2.5a3 3 0 0 0-3 4L3 11a1.4 1.4 0 0 0 2 2l4.5-4.5a3 3 0 0 0 4-3l-1.8 1.8-1.7-.3-.3-1.7z" />,
  // dial gauge: instruments
  instruments: <><circle cx="8" cy="9" r="5" /><path d="M8 9l2.5-2.5M8 4v1M3 9h1M12 9h1" /></>,
  other: <><rect x="3" y="3" width="10" height="10" rx="1.5" /><path d="M3 7h10" /></>,
};

export function CategoryIcon({ category, className }: { category: MachineCategory; className?: string }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="1.4"
      strokeLinecap="round" strokeLinejoin="round" className={cx("size-4 shrink-0", className)}>
      {PATHS[CATEGORY_GROUP[category]]}
    </svg>
  );
}

/** Icon + category label, muted; used in machine lists, plant cards and the installed base. */
export function CategoryLabel({ category, className }: { category: MachineCategory | null; className?: string }) {
  if (!category) return null;
  return (
    <span className={cx("inline-flex items-center gap-1.5 text-xs text-ink-muted", className)}>
      <CategoryIcon category={category} />
      <span>{categoryLabel(category)}</span>
    </span>
  );
}
