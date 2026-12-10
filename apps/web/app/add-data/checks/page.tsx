"use client";
/**
 * /add-data/checks?line=…&import=kind:id: input checks (brief 153). Rows that look wrong (a 900-minute stop typed
 * for 90, a reading in the wrong unit) are flagged by fixed rules before they bend MTTR and the impact number; a
 * person keeps, fixes or excludes each one. Read only toward plant systems.
 */
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ButtonLink, EmptyState, PageHeader } from "@/components/ui/primitives";
import { InputChecksView } from "@/features/input-checks/input-checks-view";
import { getLine } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

function InputChecks() {
  const params = useSearchParams();
  const id = params?.get("line") ?? "";
  const line = useLoad(() => (id ? getLine(id) : Promise.resolve(null)), [id]);
  return (
    <div className="mx-auto max-w-[1400px] space-y-4">
      <PageHeader eyebrow={line.data?.name ?? "Add data"} title="Input checks"
        description="One wrong entry can move MTTR more than a month of real work. Fixed rules compare every imported row with this line's own history; you keep, fix or exclude what looks unusual." />
      {!id ? (
        <EmptyState title="Pick a line first" body="Input checks compare rows with one line's own history."
          action={<ButtonLink variant="primary" href="/lines">Open lines</ButtonLink>} />
      ) : (
        <InputChecksView lineId={id} initial={params?.get("import")} />
      )}
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<SkeletonRows rows={5} />}><InputChecks /></Suspense>;
}
