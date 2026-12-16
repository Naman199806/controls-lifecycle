"use client";
import Link from "next/link";
import { useState } from "react";
import { Combobox, type Option } from "@/components/ui/combobox";
import { useLoad } from "@/features/plants/use-load";
import { listPlantProjects } from "@/features/projects/api";
import { addTicketToProject, useAllBoards, useTicketProjects } from "@/features/projects/board-store";
import { usePlantId } from "./data";
import { suggestProjects } from "./rank";
import type { PickerProps } from "./shared";

export function ProjectPicker({ t, canEdit }: PickerProps) {
  const mine = useTicketProjects(t.id);
  const plantId = usePlantId();
  const [wanted, setWanted] = useState(false);
  const [error, setError] = useState("");
  const list = useLoad(async () => (wanted && plantId ? (await listPlantProjects(plantId)).items : null), [wanted, plantId]);
  const boards = useAllBoards((list.data ?? []).map((p) => p.id));
  const options = (query: string): Option[] => suggestProjects(
    (list.data ?? []).map((p) => ({ ...p, plant_wide: boards[p.id]?.board.scope === "plant" })), t.line_id, mine.map((p) => p.project_id), query,
  ).map((p) => ({ id: p.id, label: p.title, detail: p.plant_wide ? "Plant-wide" : p.line_name }));
  return (
    <>
      {mine.length === 0 ? <p className="text-sm text-ink-muted">Not in a project.</p>
        : <ul aria-label="Projects" className="space-y-1">{mine.map((p) => (
          <li key={p.project_id} className="text-sm"><Link className="text-accent-strong hover:underline" href={p.href}>{p.title}</Link>
            <span className="block text-xs text-ink-muted">Status in the project: {p.status}</span></li>))}</ul>}
      {canEdit && <Combobox label="Add to project" placeholder="Add to project" options={options} onOpen={() => setWanted(true)}
        empty={list.error ? "Could not load the projects." : list.data === null ? "Loading projects…" : "No open project for this line."}
        onPick={(o) => {
          setError("");
          addTicketToProject(o.id, o.label, { id: t.id, title: t.title, owner: t.owner.name, team: t.team, kind: t.kind, priority: t.priority, line_id: t.line_id, machine_id: t.machine_id, due_on: t.due_on })
            .catch((e) => setError(e instanceof Error ? e.message : "That did not work."));
        }} />}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </>
  );
}
