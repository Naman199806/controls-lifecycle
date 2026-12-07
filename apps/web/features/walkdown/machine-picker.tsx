"use client";
/** Pick plant → line → machine with big tap rows. Each step is a URL (?plant=&line=), so Back works. */
import { ErrorNotice } from "@/components/ui/error-notice";
import { ButtonLink, EmptyState, PageHeader, Skeleton } from "@/components/ui/primitives";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { getLine, getPlant, listLines, listMachines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { loadLocal } from "./api";
import { TapList, TapRow } from "./ui";

const enc = encodeURIComponent;

function ListSkeleton() {
  return (
    <div aria-label="Loading" className="overflow-hidden rounded-lg border border-line bg-surface">
      {[0, 1, 2].map((i) => (
        <div key={i} className="flex min-h-14 items-center gap-3 border-b border-line px-4 last:border-b-0">
          <div className="flex-1 space-y-1.5"><Skeleton className="h-4 w-40" /><Skeleton className="h-3 w-24" /></div>
        </div>
      ))}
    </div>
  );
}

function StepList<T extends { id: string; name: string }>({ label, load, empty, href, meta }: {
  label: string;
  load: { data: T[] | null; error: unknown; reload: () => void };
  empty: { title: string; body: string; action: React.ReactNode };
  href: (x: T) => string;
  meta?: (x: T) => React.ReactNode;
}) {
  if (load.error) return <ErrorNotice error={load.error} />;
  if (!load.data) return <ListSkeleton />;
  if (!load.data.length) return <EmptyState title={empty.title} body={empty.body} action={empty.action} />;
  return (
    <TapList label={label}>
      {load.data.map((x) => <li key={x.id}><TapRow href={href(x)} title={x.name} meta={meta?.(x)} /></li>)}
    </TapList>
  );
}

export function MachinePicker({ plantId, lineId }: { plantId?: string; lineId?: string }) {
  const plants = useLoad(() => (plantId ? Promise.resolve(null) : listPlants()), [plantId]);
  const plant = useLoad(() => (plantId ? getPlant(plantId) : Promise.resolve(null)), [plantId]);
  const lines = useLoad(() => (plantId && !lineId ? listLines(plantId) : Promise.resolve(null)), [plantId, lineId]);
  const line = useLoad(() => (lineId ? getLine(lineId) : Promise.resolve(null)), [lineId]);
  const machines = useLoad(() => (lineId ? listMachines(lineId) : Promise.resolve(null)), [lineId]);
  const local = typeof window === "undefined" ? {} : loadLocal();

  const step = lineId ? "machine" : plantId ? "line" : "plant";
  const crumbs = [
    { label: "Walkdown", href: "/walkdown" },
    ...(plantId ? [{ label: plant.data?.name ?? "Plant", href: lineId ? `/walkdown?plant=${enc(plantId)}` : undefined }] : []),
    ...(lineId ? [{ label: line.data?.name ?? "Line" }] : []),
  ];

  return (
    <div className="mx-auto max-w-xl space-y-4">
      {step !== "plant" && <Breadcrumbs items={crumbs} />}
      <PageHeader
        eyebrow={step === "plant" ? "Step 1 of 3" : step === "line" ? "Step 2 of 3" : "Step 3 of 3"}
        title={step === "plant" ? "Walkdown" : step === "line" ? "Pick a line" : "Pick a machine"}
        description={step === "plant"
          ? "Walk a machine's cabinets and record what is really there. Works without signal; it syncs when you are back online."
          : step === "line" ? "Which line are you standing at?" : "Which machine are you checking?"} />
      {step === "plant" && (
        <StepList label="Plants" load={{ ...plants, data: plants.data }} href={(p) => `/walkdown?plant=${enc(p.id)}`}
          empty={{ title: "No plants yet", body: "A walkdown starts from a plant, line and machine. Add a plant first.", action: <ButtonLink href="/plants" variant="primary">Add a plant</ButtonLink> }} />
      )}
      {step === "line" && plantId && (
        <StepList label="Lines" load={lines} href={(l) => `/walkdown?plant=${enc(plantId)}&line=${enc(l.id)}`}
          empty={{ title: "No lines in this plant", body: "Add the line you want to walk on the plant page.", action: <ButtonLink href={`/plants/${enc(plantId)}`}>Open plant</ButtonLink> }} />
      )}
      {step === "machine" && lineId && (
        <StepList label="Machines" load={machines} href={(m) => `/walkdown?machine=${enc(m.id)}`}
          meta={(m) => {
            const w = local[m.id];
            return w && !w.finished ? "Walkdown in progress" : w?.finished ? "Last walkdown finished" : "No walkdown yet";
          }}
          empty={{ title: "No machines on this line", body: "Add the machine on the line page, even if it has no PLC file. You can add its parts during the walkdown.", action: <ButtonLink href={`/lines/${enc(lineId)}`}>Open line</ButtonLink> }} />
      )}
    </div>
  );
}
