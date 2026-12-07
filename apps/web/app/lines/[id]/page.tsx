"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Empty, Loading } from "@/components/ui/states";
import { createMachine, getLine, getPlant, listMachines } from "@/features/plants/api";
import { NameForm } from "@/features/plants/name-form";
import { useLoad } from "@/features/plants/use-load";

const field = "border border-slate-400 px-2 py-1";

function LinePageInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const machines = useLoad(() => listMachines(id), [id]);
  const [criticality, setCriticality] = useState("");
  const [downtime, setDowntime] = useState("");

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <Loading />;
  const { line, plant } = ctx.data;
  return (
    <div className="space-y-3">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` }, { label: line.name }]} />
      <h1 className="text-lg font-semibold">{line.name}</h1>
      <NameForm label="Add machine" placeholder="Filler FL-200" onSubmit={async (name) => {
        await createMachine(id, { name, criticality: criticality ? Number(criticality) : null, downtime_cost_per_hour: downtime ? Number(downtime) : null });
        setDowntime(""); setCriticality(""); machines.reload();
      }}>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">Criticality</span>
          <select className={field} value={criticality} onChange={(e) => setCriticality(e.target.value)}>
            <option value="">—</option>
            {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}{n === 5 ? " (line stops)" : n === 1 ? " (low)" : ""}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">Downtime $/h (optional)</span>
          <input className={`${field} w-28`} type="number" min={0} step={50} value={downtime} onChange={(e) => setDowntime(e.target.value)} />
        </label>
      </NameForm>
      {machines.error != null ? <ErrorNotice error={machines.error} /> : !machines.data ? <Loading /> : machines.data.length === 0 ? (
        <Empty>No machines on this line yet. Add one above, then upload its PLC project to list its devices.</Empty>
      ) : (
        <table className="w-full border border-slate-300 bg-white">
          <thead className="bg-slate-100 text-left"><tr><th className="px-3 py-1">Machine</th><th className="px-3 py-1">Criticality</th><th className="px-3 py-1">Downtime $/h</th></tr></thead>
          <tbody>
            {machines.data.map((m) => (
              <tr key={m.id} className="border-t border-slate-200">
                <td className="px-3 py-1"><Link className="text-sky-800 underline" href={`/machines/${encodeURIComponent(m.id)}`}>{m.name}</Link></td>
                <td className="px-3 py-1">{m.criticality ?? "—"}</td>
                <td className="px-3 py-1">{m.downtime_cost_per_hour != null ? `$${m.downtime_cost_per_hour.toLocaleString("en-US")}` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export default function LinePage() {
  return <Suspense fallback={<Loading />}><LinePageInner /></Suspense>;
}
