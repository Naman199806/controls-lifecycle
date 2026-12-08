"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useMemo } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { PageHeader } from "@/components/ui/primitives";
import { parseOpenFrom } from "@/features/incidents/logic";
import { NewIncidentForm } from "@/features/incidents/new-incident-form";
import { SkeletonRows } from "@/features/plants/skeleton-list";

function NewIncidentInner() {
  const params = useSearchParams();
  const key = params.toString();
  // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on the query string, not the params object
  const from = useMemo(() => parseOpenFrom((k) => params.get(k)), [key]);
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Incidents", href: "/incidents" }, { label: "New incident" }]} />
      <PageHeader title="New incident" description="Open the shared record now; log what you check and try as you go." />
      <NewIncidentForm from={from} />
    </div>
  );
}

export default function NewIncidentPage() {
  return <Suspense fallback={<SkeletonRows rows={5} />}><NewIncidentInner /></Suspense>;
}
