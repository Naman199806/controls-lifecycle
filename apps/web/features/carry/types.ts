/** From the generated OpenAPI schema (services/api/src/api/routes/carry.py, brief 359). */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Carry = S["CarryOut"];
export type CarryItem = S["CarryItemOut"];
export type Carried = S["CarriedOut"];
export type CarryFix = S["CarryFixOut"];
export type CarryIn = Omit<S["CarryIn"], "your_name"> & { your_name?: string };
export type Repair = S["RepairOut"];
export type RepairState = S["RepairStateOut"];
export type CarriedOver = S["CarriedOverOut"];
export type Answer = "lasting" | "temporary";
export type SourceKind = Repair["source_kind"];
export type HandoverKind = Carry["kind"];
