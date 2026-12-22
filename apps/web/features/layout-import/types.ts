/** Brief 317: the import screen's shapes, from the generated contract (briefs 307 and 308). */
import type { components } from "../../lib/api/schema";

type S = components["schemas"];

export type PreviewItem = S["LayoutImportItemOut"];
/** The preview, or the worker job's result for a large drawing (the same, without the line's name). */
export type Preview = Omit<S["LayoutImportPreviewOut"], "line_id" | "line">;
export type ConfirmBody = S["LayoutImportConfirmIn"];
export type Confirmed = S["LayoutImportDrawingOut"];
export type Background = S["LineLayoutBackgroundBody"];
export type Choice = { use: boolean; machine: string };
export type Choices = Record<string, Choice>;
export type Pending = { jobId: string; fileName: string };
export interface Underlay { href: string; x: number; y: number; width: number; height: number; rotation: number }
