"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Empty, Loading } from "@/components/ui/states";
import { createMachine, getLine, getPlant, listMachines } from "@/features/plants/api";
import { NameForm } from "@/features/plants/name-form";
import { CATEGORY_LABELS, MACHINE_CATEGORIES, type MachineCategory } from "@/features/plants/types";
import { useLoad } from "@/features/plants/use-load";

const field = "border border-slate-400 px-2 py-1";

function LinePageInner() {
  const { id } = useParams<{ id: string }>();
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const machines = useLoad(() => listMachines(id), [id]);
  const [category, setCategory] = useState<MachineCategory>("plc_cell");
  const [criticality, setCriticality] = useState("");
  const [oem, setOem] = useState("");

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <Loading />;
  const { line, plant } = ctx.data;
  return (
    <div className="space-y-3">
      <Breadcrumbs items={[{ label: "Plants", href: "/plants" }, { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` }, { label: line.name }]} />
      <h1 className="text-lg font-semibold">{line.name}</h1>
      <NameForm label="Add machine" placeholder="Filler FL-200" onSubmit={async (name) => {
        await createMachine(id, { name, category, oem: oem.trim() || undefined, criticality: criticality ? Number(criticality) : undefined });
        setOem(""); setCriticality(""); machines.reload();
      }}>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">Category</span>
          <select className={field} value={category} onChange={(e) => setCategory(e.target.value as MachineCategory)}>
            {MACHINE_CATEGORIES.map((c) => <option key={c} value={c}>{CATEGORY_LABELS[c]}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">OEM (optional)</span>
          <input className={`${field} w-36`} value={oem} onChange={(e) => setOem(e.target.value)} />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs text-slate-600">Criticality</span>
          <select className={field} value={criticality} onChange={(e) => setCriticality(e.target.value)}>
            <option value="">—</option>
            {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}{n === 5 ? " (line stops)" : n === 1 ? " (low)" : ""}</option>)}
          </select>
        </label>
      </NameForm>
      {machines.error != null ? <ErrorNotice error={machines.error} /> : !machines.data ? <Loading /> : machines.data.length === 0 ? (
        <Empty>No machines on this line yet. Add one above, then upload its PLC project to list its devices.</Empty>
      ) : (
        <table className="w-full border border-slate-300 bg-white">
          <thead className="bg-slate-100 text-left"><tr><th className="px-3 py-1">Machine</th><th className="px-3 py-1">Category</th><th className="px-3 py-1">OEM / model</th><th className="px-3 py-1">Criticality</th></tr></thead>
          <tbody>
            {machines.data.map((m) => (
              <tr key={m.id} className="border-t border-slate-200">
                <td className="px-3 py-1"><Link className="text-sky-800 underline" href={`/machines/${encodeURIComponent(m.id)}`}>{m.name}</Link></td>
                <td className="px-3 py-1">{CATEGORY_LABELS[m.category] ?? m.category}</td>
                <td className="px-3 py-1">{[m.oem, m.model].filter(Boolean).join(" ") || "—"}</td>
                <td className="px-3 py-1">{m.criticality ?? "—"}</td>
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
