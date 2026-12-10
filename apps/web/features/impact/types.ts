/** Downtime minutes recovered (brief 140): the shapes `rules.impact` returns, straight from the API contract. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type ImpactResult = S["ImpactResult"];
export type ImpactSide = S["ImpactSide"];
export type ImpactFigure = S["ImpactFigure"];
export type ImpactCheck = S["ImpactCheck"];
export type ImpactCost = S["ImpactCost"];
