"use client";
/** Settings › Integrations: the CMMS list, or one vendor's setup with ?setup=<vendor> (brief 146). */
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { IntegrationsView } from "@/features/integrations/integrations-view";
import { SetupView } from "@/features/integrations/setup-view";
import { guideFor } from "@/features/integrations/vendors";
import { ListSkeleton } from "@/features/tenants/settings-ui";
import { MayRead, NotForYou } from "@/features/access/may-read";

function Content() {
  const guide = guideFor(useSearchParams().get("setup"));
  return guide ? <SetupView key={guide.vendor} guide={guide} /> : <IntegrationsView />;
}

export default function IntegrationsPage() {
  return <MayRead read="/integrations" otherwise={<NotForYou why="staff" />}><Suspense fallback={<ListSkeleton rows={3} label="Loading integrations" />}><Content /></Suspense></MayRead>;
}
