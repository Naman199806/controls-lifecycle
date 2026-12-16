/** Plant and company roll-up shapes (brief 219), from the API contract. */
import type { components } from "../../lib/api/schema";

type S = components["schemas"];
export type PlantOverview = S["PlantOverviewOut"];
export type CompanyOverview = S["CompanyOverviewOut"];
export type LineRow = S["RollupLineRow"];
export type PlantRow = S["RollupPlantRow"];
export type Totals = S["RollupTotals"];
export type TotalsWithExclusions = S["RollupTotalsWithExclusions"];
export type Losses = S["RollupLosses"];
export type HelpRow = S["RollupHelpRow"];
export type OperationsPerson = S["OperationsPerson"];
