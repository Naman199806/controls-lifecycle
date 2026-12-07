"use client";
import { Suspense } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Empty, Loading } from "@/components/ui/states";
import { createLine, createStoreroom, getPlant, listLines, listStorerooms } from "@/features/plants/api";
import { NameForm } from "@/features/plants/name-form";
import { useLoad } from "@/features/plants/use-load";

function PlantPageInner() {
  const { id } = useParams<{ id: string }>();
  const plant = useLoad(() => getPlant(id), [id]);
  const lines = useLoad(() => listLines(id), [id]);
  const rooms = useLoad(() => listStorerooms(id), [id]);
  if (plant.error != null) return <ErrorNotice error={plant.error} />;
  if (!plant.data) return <Loading />;
  const p = plant.data;
  return (
    <div className="space-y-4">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: p.name }]} />
      <h1 className="text-lg font-semibold">{p.name} {p.site_code && <span className="font-mono text-base font-normal text-slate-600">{p.site_code}</span>}</h1>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <section className="space-y-2">
          <h2 className="font-semibold">Lines</h2>
          <NameForm label="Add line" placeholder="Line 3 – Filling" onSubmit={async (name) => { await createLine(id, { name }); lines.reload(); }} />
          {lines.error != null ? <ErrorNotice error={lines.error} /> : !lines.data ? <Loading /> : lines.data.length === 0 ? (
            <Empty>No lines yet. Add a production line, then add the machines on it.</Empty>
          ) : (
            <ul className="divide-y divide-slate-200 border border-slate-300 bg-white">
              {lines.data.map((l) => (
                <li key={l.id} className="px-3 py-2"><Link className="text-sky-800 underline" href={`/lines/${encodeURIComponent(l.id)}`}>{l.name}</Link></li>
              ))}
            </ul>
          )}
        </section>
        <section className="space-y-2">
          <h2 className="font-semibold">Storerooms</h2>
          <NameForm label="Add storeroom" placeholder="Main crib" onSubmit={async (name) => { await createStoreroom(id, { name }); rooms.reload(); }} />
          {rooms.error != null ? <ErrorNotice error={rooms.error} /> : !rooms.data ? <Loading /> : rooms.data.length === 0 ? (
            <Empty>No storerooms yet. Add one so machine coverage can count your spares. <Link className="underline" href="/storeroom">Import stock</Link></Empty>
          ) : (
            <ul className="divide-y divide-slate-200 border border-slate-300 bg-white">
              {rooms.data.map((r) => <li key={r.id} className="px-3 py-2">{r.name}</li>)}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}

export default function PlantPage() {
  return <Suspense fallback={<Loading />}><PlantPageInner /></Suspense>;
}
