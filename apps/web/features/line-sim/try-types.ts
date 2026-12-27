/** Shapes of the try-a-change routes (brief 347), from the generated OpenAPI types. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type TryOut = S["TryOut"];
export type TryIn = S["TryIn"];
export type TryKind = TryOut["kind"];
export type TryNote = S["Note"];
export type ProjectEstimate = S["ProjectEstimateOut"];
export type KeepIn = S["KeepIn"];
