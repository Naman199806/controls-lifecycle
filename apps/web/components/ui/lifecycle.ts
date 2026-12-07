/** Lifecycle vocabulary shared by StatusPill and the dashboard. Pure, so it can be unit-tested. */
export type LifecycleStatus = "active" | "active_mature" | "end_of_life" | "discontinued" | "unknown";

export const LIFECYCLE_STATUSES: LifecycleStatus[] = ["active", "active_mature", "end_of_life", "discontinued", "unknown"];

export const LIFECYCLE_LABEL: Record<LifecycleStatus, string> = {
  active: "Active",
  active_mature: "Active Mature",
  end_of_life: "End of Life",
  discontinued: "Discontinued",
  unknown: "Unknown",
};

/** Higher is worse. Used to sort by risk when scores tie. */
export const LIFECYCLE_SEVERITY: Record<LifecycleStatus, number> = {
  discontinued: 4, end_of_life: 3, active_mature: 2, unknown: 1, active: 0,
};

/** Maps free-text statuses from the API/mock data to the five canonical ones. */
export function toLifecycleStatus(raw: string | null | undefined): LifecycleStatus {
  const s = (raw ?? "").trim().toLowerCase().replace(/[\s-]+/g, "_");
  if (s === "active") return "active";
  if (s.includes("mature")) return "active_mature";
  if (s.includes("end_of_life") || s === "eol" || s.includes("end_of_sale")) return "end_of_life";
  if (s.includes("discontinued") || s.includes("obsolete") || s === "silent") return "discontinued";
  return "unknown";
}
