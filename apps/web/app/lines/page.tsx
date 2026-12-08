"use client";
/** All lines (brief 103): the Lines menu item opens the last line you visited; this page is one click away. */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { ButtonLink, EmptyState, PageHeader } from "@/components/ui/primitives";
import { useShell } from "@/components/shell/shell-state";
import { loadHierarchy } from "@/features/search";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

export default function AllLinesPage() {
  const { data, error } = useLoad(loadHierarchy, []);
  const { lastLine } = useShell();
  return (
    <div className="mx-auto max-w-[1400px]">
      <PageHeader title="All lines" description="Every line in every plant. Open one to see its machines, losses, shift and plans."
        actions={<ButtonLink href="/plants">Plants</ButtonLink>} />
      {error != null ? <ErrorNotice error={error} /> : !data ? <SkeletonRows rows={4} label="Loading lines" /> : data.lines.length === 0 ? (
        <EmptyState title="No lines yet" body="Lines belong to a plant. Add a plant and its lines, or import your asset register."
          action={<ButtonLink href="/add-data" variant="primary">Add data</ButtonLink>} />
      ) : (
        <div className="space-y-6">
          {data.plants.map((p) => {
            const lines = data.lines.filter((l) => l.plant_id === p.id);
            if (!lines.length) return null;
            return (
              <section key={p.id} aria-labelledby={`plant-${p.id}`}>
                <h2 id={`plant-${p.id}`} className="mb-2 text-sm font-semibold text-ink">
                  <Link href={`/plants/${encodeURIComponent(p.id)}`} className="hover:underline">{p.name}</Link>
                </h2>
                <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {lines.map((l) => {
                    const n = data.machines.filter((m) => m.line_id === l.id).length;
                    return (
                      <li key={l.id}>
                        <Link href={`/lines/${encodeURIComponent(l.id)}`}
                          className="flex min-h-16 items-center justify-between gap-3 rounded-lg border border-line bg-surface px-4 py-3 shadow-card hover:border-line-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent">
                          <span className="min-w-0">
                            <span className="block truncate text-sm font-semibold text-ink">{l.name}</span>
                            <span className="text-xs text-ink-muted tabular-nums">{n} machine{n === 1 ? "" : "s"}</span>
                          </span>
                          {l.id === lastLine && <span className="shrink-0 rounded bg-accent-soft px-1.5 py-0.5 text-xs text-accent-strong">Last visited</span>}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
