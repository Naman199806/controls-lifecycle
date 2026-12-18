"use client";
/** A department or plant weekly review (brief 241): the same meeting engine as a line, with its own scope. The 226 and 234
 *  pages link here. */
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { PageQuestion } from "@/components/ui/page-parts";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { MeetingPanel } from "./meeting-panel";
import type { ScopeKind } from "./meeting-types";

function Inner({ kind }: { kind: Exclude<ScopeKind, "line"> }) {
  const { id } = useParams<{ id: string }>();
  const q = useSearchParams();
  const router = useRouter();
  const week = q.get("week");
  const plant = q.get("plant");
  const label = kind === "plant" ? "Plant" : "Department";
  const backHref = kind === "plant" ? `/plant/${encodeURIComponent(id)}` : `/departments/${encodeURIComponent(id)}`;
  const scope = { kind, ref: id, plantId: plant, name: undefined };
  return (
    <div className="mx-auto max-w-7xl">
      <Breadcrumbs items={[{ label, href: backHref }, { label: "Weekly review" }]} />
      <PageQuestion context={<>{label} review</>} question="What do we need to decide this week?" />
      {kind === "department" && !plant ? (
        <p className="rounded-md border border-line bg-surface p-4 text-sm text-ink-muted">Open this review from the department page: it needs to know which plant it is for. <Link className="underline" href={backHref}>Back to the department</Link></p>
      ) : (
        <>
          <p className="mb-3 text-sm text-ink-muted">Week of <input aria-label="Pick a week" type="date" className="h-9 rounded-md border border-line-strong bg-surface px-2" value={week ?? ""} onChange={(e) => router.push(`?${new URLSearchParams({ ...(plant ? { plant } : {}), ...(e.target.value ? { week: e.target.value } : {}) })}`)} /> (any day of the week; empty is the last finished week)</p>
          <MeetingPanel scope={scope} week={week} startOpen={q.get("meeting") === "1"} />
        </>
      )}
    </div>
  );
}

export function ScopeReviewPage({ kind }: { kind: Exclude<ScopeKind, "line"> }) {
  return <Suspense fallback={<SkeletonRows rows={6} />}><Inner kind={kind} /></Suspense>;
}
