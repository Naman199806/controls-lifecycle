/** Pilot command center types (brief 306), from the generated OpenAPI schema. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type CommandItem = S["PilotCommandItem"];
export type CommandList = S["PilotCommandList"];
export type CommandPage = S["PilotCommandPage"];
export type CommandNote = S["PilotCommandNote"];
export type CommandKpi = S["PilotCommandKpi"];
export type CommandGroup = S["PilotCommandGroup"];
export type Rag = CommandPage["status"];
export type Decision = CommandPage["decision"];
export type CheckState = CommandPage["checklist"][number]["state"];
