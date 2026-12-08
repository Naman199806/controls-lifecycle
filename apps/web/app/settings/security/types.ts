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
