/** HMI types, from the generated OpenAPI schema (services/api/src/api/routes/hmi.py). */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type HmiView = S["HmiViewOut"];
export type HmiFault = S["HmiFaultOut"];
export type HmiSpare = S["HmiSpareOut"];
export type HmiIncident = S["HmiIncidentOut"];
export type AlarmRow = S["AlarmRowOut"];
export type AlarmMapPage = S["AlarmMapPage"];
export type MapReview = S["MapReviewOut"];
export type AlarmMapUpload = S["AlarmMapUploadOut"];
export type HistoryImport = S["HmiHistoryOut"];
export type HmiSettings = S["HmiSettingsOut"];
export type HmiToken = S["HmiTokenOut"];
export type HmiTokenCreated = S["HmiTokenCreated"];
export type HmiState = "running" | "stopped" | "faulted" | "idle";
