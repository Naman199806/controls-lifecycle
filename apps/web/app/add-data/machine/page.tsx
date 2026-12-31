"use client";
/**
 * /add-data/machine?line=…&next=…: pick a machine on a line, then go straight to the page that takes the data (Add data hub: HMI alarms,
 * process data). `?next=hmi` opens the HMI view setup, `?next=process` the machine's Process tab, anything else
 * the machine page.
 */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, PageHeader } from "@/components/ui/primitives";
import { getLine, listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";

const NEXT: Record<string, { title: string; href: (id: string) => string }> = {
  hmi: { title: "HMI alarms: pick a machine", href: (id) => `/hmi/setup/${encodeURIComponent(id)}` },
  process: { title: "Process data: pick a machine", href: (id) => `/machines/${encodeURIComponent(id)}/process` },
};

function Picker() {
  const params = useSearchParams();
  const id = params?.get("line") ?? "";
  const next = params?.get("next") ?? "";
  const target = NEXT[next] ?? { title: "Machines on this line", href: (m: string) => `/machines/${encodeURIComponent(m)}` };
  const line = useLoad(() => (id ? getLine(id) : Promise.resolve(null)), [id]);
  const machines = useLoad(() => (id ? listMachines(id) : Promise.resolve([])), [id]);
  if (!id) return <ErrorNotice error={new Error("Pick a line first: open Lines, then Add data.")} />;
  if (line.error != null) return <ErrorNotice error={line.error} />;
  if (machines.error != null) return <ErrorNotice error={machines.error} />;
  if (!line.data || !machines.data) return <SkeletonRows rows={5} label="Loading machines" />;
  const list = machines.data;
  return (
    <div className="mx-auto max-w-[900px] space-y-4">
      <PageHeader eyebrow={line.data.name} title={target.title} description="Choose the machine the data is for." />
      <Card>
        {list.length === 0 ? (
          <p className="px-4 py-6 text-sm text-ink-muted">This line has no machines yet. Add them from the line page or import an asset list.</p>
        ) : (
          <ul className="divide-y divide-line">
            {list.map((m) => (
              <li key={m.id}>
                <Link href={target.href(m.id)} className="flex items-center justify-between px-4 py-3 text-sm hover:bg-surface-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
                  <span className="font-medium text-ink">{m.name}</span>
                  <span aria-hidden="true" className="text-ink-muted">›</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<SkeletonRows rows={5} />}><Picker /></Suspense>;
}
