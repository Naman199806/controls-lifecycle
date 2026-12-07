"use client";
import Link from "next/link";
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Empty, Loading } from "@/components/ui/states";
import { createPlant, listPlants } from "@/features/plants/api";
import { NameForm } from "@/features/plants/name-form";
import { useLoad } from "@/features/plants/use-load";

export default function PlantsPage() {
  const { data, error, reload } = useLoad(listPlants, []);
  const [siteCode, setSiteCode] = useState("");
  return (
    <div className="space-y-3">
      <Breadcrumbs items={[{ label: "Plants" }]} />
      <h1 className="text-lg font-semibold">Plants</h1>
      <NameForm label="Add plant" placeholder="Akron Assembly" onSubmit={async (name) => {
        await createPlant({ name, site_code: siteCode.trim() || undefined }); setSiteCode(""); reload();
      }}>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">Site code (optional)</span>
          <input className="w-28 border border-slate-400 px-2 py-1" value={siteCode} onChange={(e) => setSiteCode(e.target.value)} placeholder="AKR" />
        </label>
      </NameForm>
      {error != null ? <ErrorNotice error={error} /> : !data ? <Loading /> : data.length === 0 ? (
        <Empty>No plants yet. Add your first plant above, then add its lines and machines.</Empty>
      ) : (
        <ul className="divide-y divide-slate-200 border border-slate-300 bg-white">
          {data.map((p) => (
            <li key={p.id} className="flex items-center justify-between px-3 py-2">
              <Link className="font-medium text-sky-800 underline" href={`/plants/${encodeURIComponent(p.id)}`}>{p.name}</Link>
              <span className="font-mono text-slate-500">{p.site_code ?? ""}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
