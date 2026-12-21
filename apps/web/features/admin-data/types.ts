/** Export, deletion and retention types, from the generated OpenAPI schema (brief 303). */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type TenantExport = S["ExportOut"];
export type ExportList = S["ExportList"];
export type DeletionRequest = S["DeletionOut"];
export type DeletionIn = S["DeletionIn"];
export type DeletionList = S["DeletionList"];
export type ReadingRetention = S["api__routes__data_retention__RetentionOut"];
export type ReadingRetentionIn = S["api__routes__data_retention__RetentionIn"];
export type RecordRetention = S["RecordRetentionOut"];
export type RecordRetentionIn = S["RecordRetentionIn"];
export type RetentionLine = S["RecordLine"];
