/** Migration center API shapes (brief 105), generated from contracts/openapi.json. Do not hand-copy these. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type SourceCard = S["MigrationSourceOut"];
export type MigrationProject = S["MigrationProjectOut"];
export type ProjectPage = S["MigrationProjectPage"];
export type MigrationProgress = S["MigrationProgressOut"];
export type MigrationStep = S["MigrationStepOut"];
export type StepPage = S["MigrationStepPage"];
export type MappingResult = S["MigrationMappingOut"];
export type DryRunReport = S["MigrationDryRunOut"];
export type DryRunStep = S["MigrationDryRunStepOut"];
export type ImportStep = S["MigrationImportStepOut"];
export type Reconciliation = S["MigrationReconciliationOut"];
export type ResyncResult = S["MigrationResyncOut"];
export type MappingTemplate = S["MigrationTemplateOut"];
export type OpenIssue = S["MigrationIssueOut"];
export type PhaseState = S["MigrationPhaseOut"];
export type Phase = MigrationProject["phase"];
export type Scope = MigrationProject["scope"];
export type SourceGroup = SourceCard["group"];
export type Method = SourceCard["methods"][number];
export type MatchedBy = MappingResult["matched_by"][string];
