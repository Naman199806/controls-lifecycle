/** Shapes the line map (brief 310) draws: the published layout of brief 307 and the live numbers of brief 284. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Layout = S["LineLayoutOut"];
export type LayoutItem = S["LineLayoutItemOut"];
export type LayoutLink = S["LineLayoutLinkOut"];
export type CurrentLayout = S["LineLayoutCurrentOut"];
