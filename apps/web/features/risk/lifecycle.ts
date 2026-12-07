/**
 * Lifecycle status per catalog number, for display and sorting only.
 *
 * The v3 API has no lifecycle lookup for installed devices yet, so with the API configured every
 * device reads "unknown". In mock mode a small synthetic table stands in so the screens can be
 * reviewed; it is labelled "Demo lifecycle data" wherever it is shown. Nothing here decides whether
 * a part is compatible or safe to install.
 */
import type { LifecycleStatus } from "../../components/ui/primitives";

export interface LifecycleInfo { status: LifecycleStatus; description: string | null }

/** Synthetic demo data (mock mode only). Keys are normalized catalog numbers. */
const DEMO: Record<string, LifecycleInfo> = {
  "1756-L61": { status: "discontinued", description: "ControlLogix 2 MB controller" },
  "1756-ENBT": { status: "discontinued", description: "ControlLogix EtherNet/IP bridge" },
  "1756-OB16E": { status: "end_of_life", description: "16 pt DC output, electronic fusing" },
  "1756-IB16": { status: "active", description: "16 pt DC input" },
  "20G1ANC022JN0NNNNN": { status: "active_mature", description: "PowerFlex 755 AC drive" },
};

export const DEMO_SOURCE_LABEL = "Demo lifecycle data";

export function lifecycleOf(catalogNumber: string, demo: boolean): LifecycleInfo {
  return (demo ? DEMO[catalogNumber] : undefined) ?? { status: "unknown", description: null };
}

/** Higher is worse. Unknown ranks between active and mature: we do not know, so it is not "safe". */
export const STATUS_RANK: Record<LifecycleStatus, number> = {
  discontinued: 4, end_of_life: 3, active_mature: 2, unknown: 1, active: 0,
};

export function worstStatus(statuses: LifecycleStatus[]): LifecycleStatus | null {
  let worst: LifecycleStatus | null = null;
  for (const s of statuses) if (worst == null || STATUS_RANK[s] > STATUS_RANK[worst]) worst = s;
  return worst;
}

export type StatusCounts = Record<LifecycleStatus, number>;

export function countStatuses(statuses: LifecycleStatus[]): StatusCounts {
  const c: StatusCounts = { active: 0, active_mature: 0, end_of_life: 0, discontinued: 0, unknown: 0 };
  for (const s of statuses) c[s]++;
  return c;
}

/** Share (0-1) of devices that are End of Life or Discontinued. */
export function atRiskShare(c: StatusCounts): number {
  const total = Object.values(c).reduce((a, b) => a + b, 0);
  return total ? (c.end_of_life + c.discontinued) / total : 0;
}
