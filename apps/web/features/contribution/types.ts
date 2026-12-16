/** Shapes of the contribution API (brief 229), from the generated OpenAPI types. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Settings = S["ContributionSettings"];
export type Mode = Settings["mode"];
export type Contribution = S["ContributionRecord"];
export type Metric = S["ContributionMetric"];
export type Bar = S["ContributionBar"];
export type TrendPoint = S["ContributionTrendPoint"];
export type AccessEntry = S["ContributionAccess"];
export type Team = S["ContributionTeam"];
export type Scope = "direct" | "all";
export type Sort = "name" | "department";
