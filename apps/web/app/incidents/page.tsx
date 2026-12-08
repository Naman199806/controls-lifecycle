"use client";
import { Badge, ButtonLink, PageHeader } from "@/components/ui/primitives";
import { IncidentList } from "@/features/incidents/incident-list";
import { newIncidentHref } from "@/features/incidents/logic";
import { API_CONFIGURED } from "@/lib/api";

export default function IncidentsPage() {
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader title="Incidents"
        description="One shared troubleshooting record per breakdown: every check, try and handover with its time, and what fixed it last time."
        actions={
          <div className="flex items-center gap-2">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            <ButtonLink href={newIncidentHref()} variant="primary">New incident</ButtonLink>
          </div>
        } />
      <IncidentList />
    </div>
  );
}
