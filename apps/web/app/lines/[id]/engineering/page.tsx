"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { EngineeringShell } from "@/features/library/engineering-shell";
import { LibraryView } from "@/features/library/library-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";

function Inner() {
  const p = useParams<{ id: string; fmeaId?: string; doeId?: string }>();
  return (
    <EngineeringShell lineId={p.id} title="Engineering library"
      description="Everything about this line in one place: maintenance documents, drawings, designs, fixtures, FMEAs and DOE reports, with every revision kept. Releasing a revision needs a named approver.">
      {(ctx) => <LibraryView ctx={ctx} />}
    </EngineeringShell>
  );
}

export default function Page() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner /></Suspense>;
}
