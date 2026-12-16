/** Maintenance by usage (brief 217): the API's shapes, from contracts/openapi.json. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type UsagePlan = S["UsagePlanOut"];
export type UsagePlanIn = S["UsagePlanIn"];
export type Criterion = S["CriterionOut"];
export type Meter = S["MeterOut"];
export type MeterKind = Meter["kind"];
export type ReadingIn = S["ReadingIn"];
