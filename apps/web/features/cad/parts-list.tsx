"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, ButtonLink, EmptyState, Table, Td, Th } from "@/components/ui/primitives";
import { forMachine, partStatus } from "./logic";
import type { CadPart } from "./types";

const fmtDate = (s: string) => new Date(s).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });

/** Parts newest first: table from md up, stacked cards below. Honours `?machine=` from the URL. */
export function PartsList({ items: all }: { items: CadPart[] }) {
  // Read from the URL on the client: the list only renders after its data loads in the browser, and the
  // /cad page has no Suspense boundary for useSearchParams.
  const [machineId] = useState<string | null>(() => (typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("machine")));
  const items = forMachine(all, machineId);
  const machineName = machineId ? all.find((p) => p.machine_id === machineId)?.machine_name ?? null : null;
  const scope = machineId && (
    <p className="mb-3 flex flex-wrap items-center gap-2 text-sm text-ink-muted">
      <span>Parts for {machineName ?? "this machine"}</span>
      <Link href={`/machines/${encodeURIComponent(machineId)}`} className="underline underline-offset-2 hover:text-ink">Back to the machine</Link>
      <Link href="/cad" className="underline underline-offset-2 hover:text-ink">Show all parts</Link>
    </p>
  );
  if (!items.length) {
    if (machineId) {
      return (
        <>
          {scope}
          <EmptyState title="No parts for this machine yet"
            body="Make a bracket or plate for it from a template; parts made from its improvement proposals show here too."
            action={<ButtonLink variant="primary" href="/cad/new">New part</ButtonLink>} />
        </>
      );
    }
    return (
      <EmptyState title="No parts yet"
        body="Make a sensor bracket, mounting plate, clamp block, guard panel or V-nest from a template. The shop gets a STEP file and a drawing."
        action={<ButtonLink variant="primary" href="/cad/new">New part</ButtonLink>} />
    );
  }
  return (
    <>
      {scope}
      <div className="hidden md:block">
        <Table>
          <thead>
            <tr><Th>Part</Th><Th>Template</Th><Th>Status</Th><Th>From</Th><Th className="text-right">Qty</Th><Th>Updated</Th></tr>
          </thead>
          <tbody>
            {items.map((p) => {
              const s = partStatus(p);
              return (
                <tr key={p.id} className="hover:bg-surface-sunken">
                  <Td>
                    <Link className="font-medium text-ink underline-offset-2 hover:underline" href={`/cad/${encodeURIComponent(p.id)}`}>{p.title}</Link>
                    {p.origin === "ai" && <span className="ml-2"><Badge tone="info">AI values</Badge></span>}
                  </Td>
                  <Td className="text-ink-muted">{p.template_label}</Td>
                  <Td><Badge tone={s.tone}>{s.label}</Badge></Td>
                  <Td className="max-w-[18rem] truncate text-ink-muted">{p.proposal_title ?? p.machine_name ?? "—"}</Td>
                  <Td className="text-right tabular-nums">{p.quantity}</Td>
                  <Td className="whitespace-nowrap text-ink-muted">{fmtDate(p.updated_at)}</Td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      </div>
      <ul className="space-y-2 md:hidden">
        {items.map((p) => {
          const s = partStatus(p);
          return (
            <li key={p.id}>
              <Link href={`/cad/${encodeURIComponent(p.id)}`}
                className="block rounded-lg border border-line bg-surface px-4 py-3 shadow-card">
                <span className="block font-medium text-ink">{p.title}</span>
                <span className="mt-0.5 block text-xs text-ink-muted">{p.template_label} · {p.quantity} pcs · {fmtDate(p.updated_at)}</span>
                <span className="mt-2 flex flex-wrap gap-2">
                  <Badge tone={s.tone}>{s.label}</Badge>
                  {p.origin === "ai" && <Badge tone="info">AI values</Badge>}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </>
  );
}
