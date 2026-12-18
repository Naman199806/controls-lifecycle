/** The weekly review meeting (brief 241). Shapes come from the generated OpenAPI types; `facts` are open objects whose
 *  fields depend on the item's kind (rules.review_meeting), typed here per kind. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Meeting = S["ReviewMtgMeetingOut"];
export type MeetingItem = S["ReviewMtgItemOut"];
export type MeetingAction = S["ReviewMtgActionOut"];
export type Carried = S["ReviewMtgCarriedOut"];
export type MeetingSummary = S["ReviewMtgSummaryOut"];
export type ScopeKind = "line" | "department" | "plant";

export interface Scope { kind: ScopeKind; ref: string; plantId?: string | null; name?: string }

export type ItemKind = "last_actions" | "kpis" | "losses" | "projects" | "tickets" | "book" | "custom";
export type CarriedState = "open" | "late" | "done" | "dropped";

export interface Person { id: string | null; name: string }

/** What the person typed to record a decision or an action. */
export interface Capture { kind: "decision" | "action"; text: string; ownerId: string; due_on: string; itemId: string | null }
