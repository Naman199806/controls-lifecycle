"use client";
/**
 * "/" per persona (brief 104): managers get the plant scorecard here; an engineer with a home line and a
 * maintenance technician are sent to their landing page (My line, My work); anyone else sees the risk dashboard.
 * Never redirects while the guided tour runs (`?tour=`).
 * Brief 173: once a person has picked a role (Plant manager, Maintenance, Line owner) Home is that role's three cards
 * and the persona redirect is skipped; until then the pages above stay, with a card asking for the role.
 */
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { ButtonLink } from "@/components/ui/primitives";
import { hidesFirstDay } from "@/features/personas/jobs";
import { homeRedirect, needsLinePick } from "@/features/personas/logic";
import { useFocus } from "@/features/focus";
import { usePersona } from "@/features/personas/persona-provider";
import { PageSkeleton } from "@/components/ui/skeleton";
import { RoleCard, useRole } from "@/features/roles";
import { FirstDayChecklist } from "@/features/onboarding/first-day-checklist";

// Brief 245: a person sees one of these Homes; the others are not in the first-load JS.
const homeLoading = () => <PageSkeleton shape="cards" label="Opening your workspace" heading />;
const FocusHome = dynamic(() => import("@/features/focus/focus-home").then((m) => m.FocusHome), { loading: homeLoading });
const EngineerHome = dynamic(() => import("./engineer-home").then((m) => m.EngineerHome), { loading: homeLoading });
const PlantScorecard = dynamic(() => import("./plant-scorecard").then((m) => m.PlantScorecard), { loading: homeLoading });
const OperatorHome = dynamic(() => import("./operator-home").then((m) => m.OperatorHome), { loading: homeLoading });
const RoleHome = dynamic(() => import("./role-home-view").then((m) => m.RoleHome), { loading: homeLoading });

/** Brief 176: a new tenant sees "Your first day" above whatever Home its person gets. */
export function HomeGate({ dashboard }: { dashboard: ReactNode }) {
  const { profile } = usePersona();
  // Brief 330: only once we know the job; operators, technicians and supervisors never see the file import list.
  return <>{profile && !hidesFirstDay(profile.job) && <FirstDayChecklist />}<HomeByPersona dashboard={dashboard} /></>;
}

function HomeByPersona({ dashboard }: { dashboard: ReactNode }) {
  const { persona, homeLineId, profile } = usePersona();
  const search = useSearchParams();
  const router = useRouter();
  const focus = useFocus();
  const { role, chosen } = useRole();
  const tour = search?.has("tour") ?? false;
  const byRole = chosen && role != null && !tour;
  // Brief 335: the operator's Home while they look at the operator's workspace; another view they pick wins.
  const operator = (profile?.operator_home ?? (profile?.job === "operator" && persona === "maintenance")) && !tour;
  // Pilot focus (brief 141): Home leads with the one number for everyone; no redirect while focus is on or loading.
  const to = operator || focus.loading || (focus.enabled && !tour) || byRole ? null : homeRedirect(persona, homeLineId, { tour });
  useEffect(() => { if (to) router.replace(to); }, [to, router]);
  if (operator) return <OperatorHome lineId={homeLineId} />;
  if (!persona || focus.loading || to) return <PageSkeleton shape="cards" label="Opening your workspace" heading />;
  if (focus.enabled && !tour) return <FocusHome lineId={focus.lineId} />;
  if (byRole) return <RoleHome key={role} role={role} />;
  if (persona === "manager") return <><RoleCard /><PlantScorecard /></>;
  if (persona === "engineer" && homeLineId && !search?.has("tour")) return <><RoleCard /><EngineerHome lineId={homeLineId} /></>;
  return (
    <>
      {!tour && <RoleCard />}
      {needsLinePick(profile) && !search?.has("tour") && (
        <div className="mx-auto mb-4 flex max-w-[1400px] flex-wrap items-center justify-between gap-3 rounded-lg border border-accent bg-accent-soft px-4 py-3">
          <p className="text-sm text-ink"><span className="font-semibold">Start with your lines.</span> Pick the lines you own and the app opens on them.</p>
          <ButtonLink className="min-h-11 md:min-h-0" href="/settings/lines" variant="primary">Pick my lines</ButtonLink>
        </div>
      )}
      {dashboard}
    </>
  );
}
