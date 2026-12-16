/** Shapes of the onboarding routes (brief 228), from the generated contract. */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Overview = S["PersonOnboardingOut"];
export type Step = S["OnboardingStep"];
export type PatchItem = S["OnboardingPatchItem"];
export type Action = S["OnboardingActionOut"];
export type KpiNumber = S["OnboardingNumber"];
export type Goal = S["OnboardingGoal"];
export type Template = S["OnboardingTemplate"];
export type ChampionPanel = S["OnboardingChampionPanel"];
export type TeamStatus = S["OnboardingTeamStatus"];
export type Funnel = S["OnboardingDepartmentFunnel"];
export type InviteBatch = S["OnboardingInviteBatchOut"];
export type InviteLink = S["OnboardingInviteLink"];
export type ChangeRequest = S["OnboardingChangeRequestOut"];
export type Champion = S["OnboardingChampionOut"];

export type StepKey = "sign_in" | "patch" | "action" | "numbers" | "goals";
export type DepartmentKey =
  | "plant_leadership" | "production" | "maintenance" | "quality" | "controls" | "process_engineering"
  | "continuous_improvement" | "npi";
