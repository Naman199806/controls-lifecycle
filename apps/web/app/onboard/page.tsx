"use client";
/** /onboard (brief 107): first line live in a day. Pick a line, then the checklist runs on it. */
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, CardHeader, EmptyState, Field, PageHeader, Select } from "@/components/ui/primitives";
import { DEMO_LINE_ID } from "@/features/onboarding/pilot-demo";
import { PilotChecklist } from "@/features/onboarding/pilot-checklist";
import { listLines, listPlants } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";

async function allLines() {
  const out: { id: string; label: string }[] = [];
  for (const p of await listPlants()) for (const l of await listLines(p.id)) out.push({ id: l.id, label: `${p.name} / ${l.name}` });
  return out;
}

function OnboardInner() {
  const params = useSearchParams();
  const router = useRouter();
  const lines = useLoad(() => (API_CONFIGURED ? allLines() : Promise.resolve([{ id: DEMO_LINE_ID, label: "Akron bottling / Filler line 1" }])), []);
  const chosen = params.get("line") ?? (!API_CONFIGURED ? DEMO_LINE_ID : null);
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader eyebrow="Pilot" title="First line live in a day"
        description="Name the line and what an hour of downtime costs, drop the files you have, and get the line health report. We only read your files and never write back to a PLC, robot, HMI or CMMS." />
      <Card>
        <CardHeader title="Line" subtitle="One pilot per line" />
        <div className="p-4">
          {lines.error != null ? <ErrorNotice error={lines.error} />
            : !lines.data ? <SkeletonRows rows={1} label="Loading lines" />
            : lines.data.length === 0
              ? <EmptyState title="No line yet" body="Create a plant and a line first, then come back to onboard it." />
              : (
                <Field label="Line to onboard">
                  <Select value={chosen ?? ""} onChange={(e) => router.replace(`/onboard?line=${encodeURIComponent(e.target.value)}`)}>
                    <option value="" disabled>Pick a line</option>
                    {lines.data.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
                  </Select>
                </Field>
              )}
        </div>
      </Card>
      {chosen && <PilotChecklist lineId={chosen} />}
    </div>
  );
}

export default function OnboardPage() {
  return <Suspense fallback={<SkeletonRows rows={4} label="Loading" />}><OnboardInner /></Suspense>;
}
