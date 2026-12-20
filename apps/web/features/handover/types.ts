/** Shift handover types, from the generated OpenAPI schema (services/api/src/api/routes/handover.py). */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Handover = S["ShiftHandoverOut"];
export type HandoverItem = S["HandoverItemOut"];
export type HandoverPage = S["ShiftHandoverPage"];
export type HandoverWaiting = S["HandoverWaitingOut"];
export type HandoverStatus = Handover["status"];
export type ItemKind = HandoverItem["kind"];
