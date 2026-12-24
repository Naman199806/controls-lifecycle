import type { components } from "./api/schema";

type S = components["schemas"];

// Generated from contracts/openapi.json via lib/api/schema.d.ts. Do not hand-copy these.
export type Controller = S["ControllerOut"];
export type Device = S["DeviceOut"];
export type IngestResult = S["IngestResponse"];
export type StoreroomItem = S["StoreroomItemModel"];
export type Match = S["MatchOut"];
export type MatchType = Match["match_type"];
export type StoreroomImportResult = S["StoreroomImportResponse"];
export type NameplateProposal = S["NameplateOut"];
export type CopilotAnswer = S["CopilotResponse"];

// UI-only types.
export type SourceType = "l5x" | "aml" | "csv";
export type ChatTurn = { role: "user" | "assistant"; text: string };

// Jobs + verdict (wave 6)
export type JobStatus = S["JobStatus"];
export type JobAccepted = S["JobAccepted"];
export type JobState = "queued" | "running" | "succeeded" | "failed" | "interrupted";
export type CandidateIn = S["CandidateIn"];
export type Citation = S["Citation"];
export type Verdict = S["Verdict"];
export type VerdictResult = Verdict["result"];

// Plants, lines, machines, storerooms (wave 8, API persistence v3)
export type Page<T> = { items: T[]; next_cursor?: string | null };
export type Plant = S["PlantOut"];
export type PlantIn = S["PlantCreate"];
export type Line = S["LineOut"];
export type LineIn = S["LineCreate"];
export type Machine = S["MachineOut"];
export type MachineIn = S["MachineCreate"];
export type StoredDevice = S["StoredDeviceOut"];
export type Storeroom = S["StoreroomOut"];
export type StoreroomIn = S["StoreroomCreate"];
export type DeviceIn = S["DeviceIn"];

// Risk scoring (POST /risk/devices)
export type RiskItemIn = S["RiskItemIn"];
export type RiskDevicesRequest = S["RiskDevicesRequest"];
export type RiskDevicesResponse = S["RiskDevicesResponse"];
export type RiskScore = S["RiskScore"];
export type RiskBand = RiskScore["band"];
export type MachineRisk = S["MachineRisk"];
export type RiskDriver = S["Driver"];
export type RiskFactor = S["Factor"];

// Migration copilot (POST /migration/plan)
export type MigrationPlanRequest = S["MigrationPlanRequest"];
export type MigrationPlanResponse = S["MigrationPlanResponse"];
export type RankedOption = S["RankedOptionOut"];

/** UI-only: the machine-ingest job result (the job contract types it as a free-form object). */
export type MachineIngestResult = { document_id?: string | null; devices_upserted: number; warnings?: string[] };

// Review queue, tenants, members, API keys (wave 10)
export type ReviewItem = S["ReviewItemOut"];
export type ReviewEvidence = S["EvidenceOut"];
export type ReviewPage = S["ReviewPage"];
export type ConfirmResult = S["ConfirmOut"];
export type Tenant = S["TenantOut"];
export type TenantRole = Tenant["role"];
export type Member = S["MemberOut"];
export type InviteIn = S["InviteCreate"];
export type InviteCreated = S["InviteCreated"];
export type InviteOut = S["InviteOut"];
export type ApiKey = S["ApiKeyOut"];
export type ApiKeyIn = S["ApiKeyCreate"];
export type ApiKeyCreated = S["ApiKeyCreated"];
