"use client";
/** Reports (brief 104): the manager's list of what to read and send: plant reports and each line's story. */
import Link from "next/link";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { ButtonLink, EmptyState, PageHeader } from "@/components/ui/primitives";
import { loadAllLines } from "@/features/personas/all-lines";
import { listPlants } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

const enc = encodeURIComponent;

function Inner() {
  const data = useLoad(async () => ({ plants: await listPlants(), lines: await loadAllLines() }), []);
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={5} label="Loading reports" />;
  const { plants, lines } = data.data;
  if (!plants.length) return <EmptyState title="No plants yet" body="Add a plant and its lines first." />;
  return (
    <div className="space-y-6">
      {plants.map((p) => (
        <section key={p.id} className="rounded-lg border border-line bg-surface shadow-card">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
            <h2 className="text-base font-semibold text-ink">{p.name}</h2>
            <Link className="text-sm text-accent-strong hover:underline" href={`/reports/plant/${enc(p.id)}`}>Plant report</Link>
          </div>
          <ul className="divide-y divide-line">
            {lines.filter((l) => l.plant === p.name).map((l) => (
              <li key={l.id}>
                <Link href={`/lines/${enc(l.id)}/story`} className="flex min-h-11 items-center justify-between px-4 py-2 hover:bg-surface-sunken">
                  <span className="text-ink">{l.name}</span><span className="text-sm text-accent-strong">Line story →</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

export default function ReportsPage() {
  return (
    <div className="mx-auto max-w-[1100px]">
      <PageHeader title="Reports" description="Plant reports to share, and each line's weekly story." actions={<ButtonLink href="/reports/schedules" variant="primary">Schedule reports</ButtonLink>} />
      <Suspense fallback={<SkeletonRows rows={5} />}><Inner /></Suspense>
    </div>
  );
}
