/** KPI library types (brief 224), straight from the generated API contract. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Library = S["KpiLibraryOut"];
export type KpiDef = S["KpiDefOut"];
export type Detail = S["KpiDetailOut"];
export type Value = S["KpiValueOut"];
export type CustomIn = S["KpiCustomIn"];
export type Preview = S["KpiCustomPreviewOut"];
export type DataStatus = Value["status"];
