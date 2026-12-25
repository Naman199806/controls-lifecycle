/**
 * Jobs (briefs 330, 335): what an owner or admin says someone does. A job picks the workspace (persona) and the line,
 * and it is what the server reads the person's permissions from. The workspace a person picks changes only what they
 * see. The same table as store.tenants. Pure: unit-tested.
 */
import { outsideRole } from "../../components/shell/role-banner-logic";
import type { RoleView } from "../lines/tabs";
import { landingPath, type Persona } from "./logic";

export type Job = "operator" | "technician" | "supervisor" | "engineer" | "manager" | "quality" | "controls";

export const JOBS: Job[] = ["operator", "technician", "supervisor", "engineer", "manager", "quality", "controls"];

export const JOB_LABEL: Record<Job, string> = {
  operator: "Operator", technician: "Technician", supervisor: "Supervisor", engineer: "Engineer", manager: "Manager",
  quality: "Quality", controls: "Controls",
};

export const JOB_HINT: Record<Job, string> = {
  operator: "Floor work only. Opens on their line: the current stop and the handover.",
  technician: "Opens on My work: today's incidents, PMs and work orders.",
  supervisor: "Opens on their line and runs it.",
  engineer: "Opens on their line, with every engineering tool.",
  manager: "Opens on the plant scorecard.",
  quality: "Owns quality limits and approvals; opens on quality work.",
  controls: "Owns PLC versions and connections; opens on controls work.",
};

export const JOB_PERSONA: Record<Job, Persona> = {
  operator: "maintenance", technician: "maintenance", supervisor: "engineer", engineer: "engineer", manager: "manager",
  quality: "quality", controls: "controls",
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

/** Brief 335: a member nobody has given a job yet. Owners and admins need none; a viewer only reads. */
export function needsJob(profile: { tenant_role: string; job?: Job | null } | null | undefined): boolean {
  return !!profile && profile.tenant_role === "member" && !profile.job;
}

/** The people who can give a job, by name. Members never see addresses, so a name that is one is left out. */
export function whoGivesJobs(members: { role?: string | null; name?: string | null }[]): string {
  const names = ["owner", "admin"].flatMap((role) => members.filter((m) => m.role === role))
    .map((m) => m.name?.trim() ?? "").filter((n) => n && !n.includes("@")).slice(0, 3);
  if (names.length === 0) return "An owner or admin of your company";
  return names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} or ${names[names.length - 1]}`;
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
