/**
 * Jobs (brief 330): what an invite says someone does. A job picks the workspace (persona) and the line, and decides
 * what Home shows. It is not a permission: the API scopes and tenant roles decide what anyone may do. The same table
 * as store.tenants. Pure: unit-tested.
 */
import { outsideRole } from "../../components/shell/role-banner-logic";
import type { RoleView } from "../lines/tabs";
import { landingPath, type Persona } from "./logic";

export type Job = "operator" | "technician" | "supervisor" | "engineer" | "manager";

export const JOBS: Job[] = ["operator", "technician", "supervisor", "engineer", "manager"];

export const JOB_LABEL: Record<Job, string> = {
  operator: "Operator", technician: "Technician", supervisor: "Supervisor", engineer: "Engineer", manager: "Manager",
};

export const JOB_HINT: Record<Job, string> = {
  operator: "Opens on their line: the current stop and the handover.",
  technician: "Opens on My work: today's incidents, PMs and work orders.",
  supervisor: "Opens on their line and runs it.",
  engineer: "Opens on their line, with every engineering tool.",
  manager: "Opens on the plant scorecard.",
};

export const JOB_PERSONA: Record<Job, Persona> = {
  operator: "maintenance", technician: "maintenance", supervisor: "engineer", engineer: "engineer", manager: "manager",
};

export function isJob(v: unknown): v is Job {
  return typeof v === "string" && (JOBS as string[]).includes(v);
}

/** People on the floor never see the file import checklist. */
export function hidesFirstDay(job: Job | null | undefined): boolean {
  return job === "operator" || job === "technician" || job === "supervisor";
}

export function landingForJob(job: Job, lineId: string | null): string {
  return job === "operator" ? "/" : landingPath(JOB_PERSONA[job], lineId);
}

/** The "This page is usually used by" banner. Never for the company owner: every page is theirs. */
export function showsRoleBanner(pathname: string, view: RoleView, tenantRole: string | null | undefined): boolean {
  return tenantRole !== "owner" && outsideRole(pathname, view);
}

export interface NowStopped { id: string; name: string; reason: string; since: string | null }

/** Every machine that is stopped or faulted right now. A stale reading says nothing about now, so it is left out. */
export function stoppedNow(machines: {
  id: string; name: string; state: string; stale?: boolean; since?: string | null;
  reason_text?: string | null; reason_code?: string | null;
}[]): NowStopped[] {
  return machines.filter((m) => !m.stale && (m.state === "stopped" || m.state === "faulted"))
    .map((m) => ({ id: m.id, name: m.name, reason: m.reason_text ?? m.reason_code ?? "No reason given", since: m.since ?? null }));
}
