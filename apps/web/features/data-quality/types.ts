/** Data quality (brief 214): the API's shapes, from contracts/openapi.json. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type DataQuality = S["DataQualityOut"];
export type Trust = S["TrustOut"];
export type Finding = S["FindingOut"];
export type SignalHealth = S["SignalOut"];
export type KpiKey = "availability" | "performance" | "quality" | "oee";
