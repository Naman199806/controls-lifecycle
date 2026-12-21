import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type MachineSummary = S["MachineSummaryOut"];
export type Sections = S["Sections"];
export type SectionKey = keyof Sections;
export type CardRole = MachineSummary["role"];
