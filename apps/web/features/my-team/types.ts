/** Manager views shapes (brief 226), from the API contract. */
import type { components } from "../../lib/api/schema";

type S = components["schemas"];
export type Team = S["TeamOut"];
export type PersonRow = S["TeamPersonRow"];
export type DottedRow = S["TeamDottedRow"];
export type GoalCounts = S["TeamGoalCounts"];
export type Rollup = S["TeamRollupOut"];
export type DepartmentRollup = S["TeamDepartmentRollup"];
export type Slip = S["TeamSlip"];
export type TeamProject = S["TeamProject"];
export type PlantView = S["TeamPlantView"];
export type Department = S["TeamDepartmentOut"];
export type Prep = S["TeamPrepOut"];
export type Notes = S["TeamNotes"];
export type SharedNote = S["TeamSharedNote"];

export interface TeamQuery {
  scope: "direct" | "all";
  manager_id?: string;
  department?: string;
  plant?: string;
  level?: string;
  cursor?: string;
}
