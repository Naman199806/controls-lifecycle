"use client";
import { useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { ButtonLink, Card, CardHeader, EmptyState, Field, Input, PageHeader } from "@/components/ui/primitives";
import { createPlant, listPlants } from "@/features/plants/api";
import { LifecycleSourceNote } from "@/features/risk/lifecycle-source";
import { NameForm } from "@/features/plants/name-form";
import { PlantCard } from "@/features/plants/plant-card";
import { loadPlantSummary } from "@/features/plants/rollup-load";
import { SkeletonCards } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { Needs } from "@/features/write-access/needs";
import { MayRead } from "@/features/access/may-read";

export default function PlantsPage() {
  const { data, error, reload } = useLoad(async () => Promise.all((await listPlants()).map(loadPlantSummary)), []);
  const [siteCode, setSiteCode] = useState("");
  return (
    <div className="mx-auto max-w-[1400px]">
      <Breadcrumbs items={[{ label: "Plants" }]} />
      <PageHeader title="Plants" description="Each plant with its lines, machines and devices. The bar shows the share of devices that are End of Life or Discontinued."
        actions={<><ButtonLink href="/team">My team</ButtonLink><MayRead read="/company/overview"><ButtonLink href="/company">Company view</ButtonLink></MayRead><LifecycleSourceNote /></>} />
      <div className="space-y-4">
        {error != null ? <ErrorNotice error={error} /> : !data ? <SkeletonCards /> : data.length === 0 ? (
          <EmptyState title="No plants yet" body="A plant holds your production lines and machines. Add your first plant below, then add its lines and machines." />
        ) : (
          <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {data.map((s) => <li key={s.plant.id}><PlantCard s={s} /></li>)}
          </ul>
        )}
        <Card>
          <CardHeader title="Add plant" subtitle="Name the site. Add lines and machines on the plant page." />
          <div className="px-4 py-3">
            <Needs action="plant_settings.edit" block><NameForm label="Add plant" placeholder="Akron Assembly" onSubmit={async (name) => {
              await createPlant({ name, site_code: siteCode.trim() || undefined }); setSiteCode(""); reload();
            }}>
              <div className="w-32">
                <Field label="Site code (optional)">
                  <Input className="h-10 font-mono" value={siteCode} onChange={(e) => setSiteCode(e.target.value)} placeholder="AKR" />
                </Field>
              </div>
            </NameForm></Needs>
          </div>
        </Card>
      </div>
    </div>
  );
}
