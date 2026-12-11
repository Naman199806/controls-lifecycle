"use client";
/** Machines and HMI screens index (brief 167): search, a line filter, a link to each machine or HMI setup, and an
 *  empty state that says how to add one. Read-only. */
import Link from "next/link";
import { useMemo, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { ButtonLink, Card, EmptyState, Input, PageHeader, Select } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { loadAllMachines } from "./load";
import { COPY, filterMachines, lineChoices, machineHref, type IndexKind } from "./logic";

export function MachineIndex({ kind }: { kind: IndexKind }) {
  const copy = COPY[kind];
  const data = useLoad(loadAllMachines, []);
  const [query, setQuery] = useState("");
  const [lineId, setLineId] = useState("");
  const rows = data.data;
  const shown = useMemo(() => (rows ? filterMachines(rows, query, lineId || null) : []), [rows, query, lineId]);
  const lines = useMemo(() => (rows ? lineChoices(rows) : []), [rows]);
  return (
    <div className="mx-auto min-w-0 max-w-[1100px] space-y-4">
      <PageHeader eyebrow="Plant" title={copy.title} description={copy.description} />
      {data.error != null ? <ErrorNotice error={data.error} /> : !rows ? <SkeletonRows rows={5} label={`Loading ${copy.title.toLowerCase()}`} /> : rows.length === 0 ? (
        <EmptyState title={copy.emptyTitle} body={copy.emptyBody} action={<ButtonLink href="/lines" variant="secondary">Go to lines</ButtonLink>} />
      ) : (
        <>
          <div className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_16rem]">
            <Input type="search" aria-label={`Search ${copy.title.toLowerCase()}`} placeholder="Search by machine, line or plant"
              value={query} onChange={(e) => setQuery(e.target.value)} />
            <Select aria-label="Line" value={lineId} onChange={(e) => setLineId(e.target.value)}>
              <option value="">All lines</option>
              {lines.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
            </Select>
          </div>
          <p className="text-sm text-ink-muted" role="status">{shown.length} of {rows.length} {rows.length === 1 ? "machine" : "machines"}</p>
          {shown.length === 0 ? (
            <EmptyState title="Nothing matches" body="Try a shorter search, or choose All lines." />
          ) : (
            <Card>
              <ul className="divide-y divide-line" aria-label={copy.title}>
                {shown.map((m) => (
                  <li key={m.id} className="flex min-h-12 items-center justify-between gap-3 px-4 py-2.5">
                    <span className="min-w-0">
                      <Link href={machineHref(kind, m.id)} className="text-sm font-medium text-ink hover:underline">{m.name}</Link>
                      <span className="block truncate text-xs text-ink-muted">{m.plantName} · {m.lineName}</span>
                    </span>
                    <ButtonLink href={machineHref(kind, m.id)} size="sm" variant="ghost">{copy.open}</ButtonLink>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
