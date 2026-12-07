"use client";
import Link from "next/link";
import { Suspense, useState } from "react";
import { useParams } from "next/navigation";
import { useResult, loadItems } from "@/lib/store";
import { Copilot } from "@/features/copilot/copilot";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { Loading } from "@/components/ui/states";
import { ReplacementCheck } from "@/features/verdict/replacement-check";
import { MigrationPlanner } from "@/features/migration/migration-planner";

function Soon({ title }: { title: string }) {
  return (
    <section className="border border-dashed border-slate-400 bg-white p-3">
      <h2 className="font-semibold">{title} <span className="ml-2 bg-slate-200 px-1.5 text-xs font-normal uppercase text-slate-600">coming soon</span></h2>
      <p className="mt-1 text-slate-500">Placeholder. Not yet available.</p>
    </section>
  );
}

function DeviceDetailInner() {
  const { id } = useParams<{ id: string }>();
  const name = decodeURIComponent(id);
  const { result, ready } = useResult();
  const [items] = useState(() => (typeof window === "undefined" ? [] : loadItems()));
  if (!ready) return <Loading />;
  const d = result.devices.find((x) => x.name === name);
  if (!d) {
    return <p>Device “{name}” not found. <Link className="underline" href="/installed-base">Back to installed base</Link></p>;
  }
  const fields: [string, string][] = [
    ["Catalog #", d.catalog_number], ["Raw catalog #", d.raw_catalog_number], ["Series", d.series ?? "—"],
    ["Vendor", d.vendor], ["Firmware", d.firmware ?? "—"], ["Parent", d.parent ?? "—"],
    ["Slot", d.slot?.toString() ?? "—"], ["Address", d.address ?? "—"], ["Keying", d.keying ?? "—"],
    ["Inhibited", d.inhibited ? "Yes" : "No"],
  ];
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[1fr_22rem]">
    <div className="min-w-0">
      <p className="mb-2"><Link className="text-sky-800 underline" href="/installed-base">← Installed base</Link></p>
      <h1 className="mb-3 text-lg font-semibold">{d.name} <span className="font-mono text-base font-normal text-slate-600">{d.catalog_number}</span></h1>
      <dl className="mb-4 grid max-w-3xl grid-cols-[10rem_1fr] border border-slate-300 bg-white">
        {fields.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="border-b border-slate-200 bg-slate-50 px-2 py-1 text-slate-500">{k}</dt>
            <dd className="border-b border-slate-200 px-2 py-1 font-mono">{v}</dd>
          </div>
        ))}
      </dl>
      <div className="mb-4">
        <ReplacementCheck key={d.name} device={d} controllerFirmware={result.controller?.firmware} />
      </div>
      <div className="mb-4">
        <MigrationPlanner key={d.name} device={d} />
      </div>
      <div className="grid max-w-3xl gap-3 md:grid-cols-2">
        <Soon title="Lifecycle status" />
        <Soon title="Risk assessment" />
      </div>
    </div>
    <Copilot devices={[d, ...result.devices.filter((x) => x !== d)]} items={items} />
    </div>
  );
}

export default function DeviceDetail() {
  return (
    <ErrorBoundary>
      <Suspense fallback={<Loading />}>
        <DeviceDetailInner />
      </Suspense>
    </ErrorBoundary>
  );
}
