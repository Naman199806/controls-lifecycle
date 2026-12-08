/** Migration center services (brief 105). Read-only toward every source system: we import copies of exports,
 *  never write back. Offline (no API configured) they run on the in-memory demo in ./center-mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { DEMO_SOURCES } from "./center-demo-data";
import { uploadFields } from "./center-logic";
import {
  mockCreateProject, mockCutover, mockDetect, mockDryRun, mockImport, mockListProjects, mockProgress, mockResync,
  mockSaveTemplate, mockSetPhase, mockSteps,
} from "./center-mock";
import type {
  DryRunStep, ImportStep, MappingResult, MappingTemplate, MigrationProgress, MigrationProject, MigrationStep, Phase,
  ProjectPage, ResyncResult, Scope, SourceCard, StepPage,
} from "./center-types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
export const OFFLINE_NOTE = "Sample data: files are not read in sample mode; the reports shown come from synthetic exports.";

function form(file: File, entity: string | null, columnMap: Record<string, string> | null): FormData {
  const f = new FormData();
  f.append("file", file);
  for (const [k, v] of Object.entries(uploadFields(entity, columnMap))) f.append(k, v);
  return f;
}

export async function listSources(): Promise<SourceCard[]> {
  if (!API_CONFIGURED) { await pause(120); return DEMO_SOURCES; }
  return (await api.get<{ items: SourceCard[] }>("/migration/sources")).items;
}

export async function listProjects(): Promise<MigrationProject[]> {
  if (!API_CONFIGURED) { await pause(150); return mockListProjects(); }
  return (await api.get<ProjectPage>("/migration/projects", { query: { limit: 100 } })).items;
}

export async function createProject(body: { name: string; source: string; scope: Scope; plant_id: string;
  line_id?: string | null }): Promise<MigrationProject> {
  if (!API_CONFIGURED) { await pause(200); return mockCreateProject(body); }
  return api.post<MigrationProject>("/migration/projects", { body });
}

export async function getProgress(id: string): Promise<MigrationProgress> {
  if (!API_CONFIGURED) { await pause(150); return mockProgress(id); }
  return api.get<MigrationProgress>(`/migration/projects/${enc(id)}`);
}

export async function listSteps(id: string): Promise<MigrationStep[]> {
  if (!API_CONFIGURED) { await pause(120); return mockSteps(id); }
  return (await api.get<StepPage>(`/migration/projects/${enc(id)}/steps`, { query: { limit: 100 } })).items;
}

export async function detectMapping(id: string, file: File, entity: string | null): Promise<MappingResult> {
  if (!API_CONFIGURED) { await pause(250); return mockDetect(id, entity); }
  return api.post<MappingResult>(`/migration/projects/${enc(id)}/detect`, { form: form(file, entity, null) });
}

export async function saveTemplate(source: string, entity: string, columnMap: Record<string, string>,
  projectId?: string): Promise<MappingTemplate> {
  if (!API_CONFIGURED) { await pause(150); return mockSaveTemplate(source, entity, columnMap, projectId); }
  return api.put<MappingTemplate>(`/migration/templates/${enc(source)}/${enc(entity)}`,
    { body: { column_map: columnMap, project_id: projectId ?? null } });
}

export async function dryRun(id: string, file: File, entity: string | null,
  columnMap: Record<string, string> | null): Promise<DryRunStep> {
  if (!API_CONFIGURED) { await pause(350); return mockDryRun(id, entity, file.name); }
  return api.post<DryRunStep>(`/migration/projects/${enc(id)}/dry-run`, { form: form(file, entity, columnMap), timeoutMs: 120_000 });
}

export async function runImport(id: string, file: File, entity: string | null,
  columnMap: Record<string, string> | null): Promise<ImportStep> {
  if (!API_CONFIGURED) { await pause(500); return mockImport(id, entity, file.name); }
  return api.post<ImportStep>(`/migration/projects/${enc(id)}/import`, { form: form(file, entity, columnMap), timeoutMs: 120_000 });
}

export async function resync(id: string, file: File, entity: string | null,
  columnMap: Record<string, string> | null): Promise<ResyncResult> {
  if (!API_CONFIGURED) { await pause(500); return mockResync(id, entity, file.name); }
  return api.post<ResyncResult>(`/migration/projects/${enc(id)}/resync`, { form: form(file, entity, columnMap), timeoutMs: 120_000 });
}

export async function setPhase(id: string, phase: Phase): Promise<MigrationProject> {
  if (!API_CONFIGURED) { await pause(150); return mockSetPhase(id, phase); }
  return api.put<MigrationProject>(`/migration/projects/${enc(id)}/phase`, { body: { phase } });
}

export async function saveCutover(id: string, body: { move_first: string[]; stays_in_source: string[]; notes: string;
  sign_off: boolean }): Promise<MigrationProject> {
  if (!API_CONFIGURED) { await pause(150); return mockCutover(id, body); }
  return api.put<MigrationProject>(`/migration/projects/${enc(id)}/cutover`, { body });
}
