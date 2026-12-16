/** Plant and department hub shapes (brief 234), from the API contract. */
import type { components } from "../../lib/api/schema";

type S = components["schemas"];
export type Hub = S["PlantHubOut"];
export type HubLine = S["PlantHubLine"];
export type HubOwner = S["PlantHubOwner"];
export type HubDepartment = S["PlantHubDepartment"];
export type HubKpi = S["PlantHubKpi"];
export type Queue = { open: number; breached: number };
