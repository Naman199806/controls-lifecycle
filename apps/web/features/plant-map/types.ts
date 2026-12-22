/** Shapes of the plant map (brief 316), from the generated API contract. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type PlantMap = S["PlantMapOut"];
export type PlantMapLine = S["PlantMapLine"];
export type LineStateRow = S["PlantMapLineState"];
export type PlanPreview = S["PlantMapPreviewOut"];
export type Outline = S["PlantMapProposal"];
export type Place = { line_id: string; footprint: number[][] };
