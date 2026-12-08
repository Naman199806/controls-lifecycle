"use client";
/**
 * "/" per persona (brief 104): managers get the plant scorecard here; an engineer with a home line and a
 * maintenance technician are sent to their landing page (My line, My work); anyone else sees the risk dashboard.
 * Never redirects while the guided tour runs (`?tour=`).
 */
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { homeRedirect } from "@/features/personas/logic";
import { usePersona } from "@/features/personas/persona-provider";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { PlantScorecard } from "./plant-scorecard";

export function HomeGate({ dashboard }: { dashboard: ReactNode }) {
  const { persona, homeLineId } = usePersona();
  const search = useSearchParams();
  const router = useRouter();
  const to = homeRedirect(persona, homeLineId, { tour: search?.has("tour") ?? false });
  useEffect(() => { if (to) router.replace(to); }, [to, router]);
  if (!persona || to) return <SkeletonRows rows={6} label="Opening your workspace" />;
  if (persona === "manager") return <PlantScorecard />;
  return <>{dashboard}</>;
}
