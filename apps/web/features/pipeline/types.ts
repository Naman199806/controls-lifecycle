/** Founder pipeline shapes (brief 142), from contracts/openapi.json (Pipeline* models in routes/pipeline.py). */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];

export type Prospect = S["PipelineProspectOut"];
export type ProspectLinks = S["PipelineLinksOut"];
export type ProspectIn = S["PipelineProspectIn"];
export type PipelineSummary = S["PipelineSummaryOut"];
export type PipelineCounts = S["PipelineCountsOut"];
export type PipelineOptions = S["PipelineOptionsOut"];
export type LinkOption = S["PipelineLinkOptionOut"];
export type PipelineImport = S["PipelineImportOut"];
export type OutreachDraft = S["PipelineDraftOut"];
export type ProspectKind = Prospect["kind"];
export type Stage = Prospect["stage"];
export type HandStage = Prospect["hand_stage"];
export type LinksIn = S["PipelineLinksIn"];
