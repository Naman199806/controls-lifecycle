/** Security settings types, from the generated OpenAPI schema (services/api/src/api/routes/tenant_admin.py). */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type SsoSettings = S["SsoSettingsOut"];
export type SsoSettingsIn = S["SsoSettingsIn"];
export type SsoDiscover = S["SsoDiscoverOut"];
export type ProviderId = S["ProviderOut"]["id"];
export type TenantExport = S["ExportOut"];
export type ExportList = S["ExportList"];
export type DeletionRequest = S["DeletionOut"];
export type DeletionIn = S["DeletionIn"];
export type DeletionList = S["DeletionList"];

/** How long tag readings are kept (brief 293). `hour_days` null: hourly data is kept. */
export interface RetentionLine { data: string; kept: string; detail: string }
export interface RetentionSettings {
  raw_days: number; minute_days: number; hour_days: number | null; is_default: boolean; lines: RetentionLine[];
}
export interface RetentionIn { raw_days: number; minute_days: number; hour_days: number | null }
