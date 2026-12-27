"use client";
/** Saved views of a line (brief 342): my own, and the ones named for everybody on the line. */
import { useState, type RefObject } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Input } from "@/components/ui/primitives";
import { useYourName } from "../machine-record/use-your-name";
import { useLoad } from "../plants/use-load";
import { Needs } from "../write-access/needs";
import { getViews, removeView, saveView, type SavedView } from "./api";
import type { ViewHandle } from "./view3d";

export function SavedViews({ lineId, handle }: { lineId: string; handle: RefObject<ViewHandle | null> }) {
  const [version, setVersion] = useState(0);
  const views = useLoad(() => getViews(lineId), [lineId, version]);
  const [name, setName] = useState("");
  const [yourName] = useYourName();
  const [error, setError] = useState<unknown>(null);
  const change = async (work: () => Promise<void>) => {
    setError(null);
    try { await work(); setVersion((v) => v + 1); } catch (e) { setError(e); }
  };
  const save = (scope: SavedView["scope"]) => {
    const shot = handle.current?.shot();
    if (!shot || !name.trim()) return;
    void change(async () => { await saveView(lineId, scope, { ...shot, name: name.trim(), your_name: yourName }); setName(""); });
  };
  return (
    <details data-saved-views className="w-full text-sm">
      <summary className="min-h-11 cursor-pointer content-center text-ink-muted">Saved views ({views.data?.length ?? 0})</summary>
      {(error ?? views.error) != null && <ErrorNotice error={error ?? views.error} />}
      <ul aria-label="Saved views" className="mb-2 flex flex-wrap gap-1">
        {(views.data ?? []).map((v) => {
          const remove = <Button size="sm" variant="ghost" aria-label={`Remove the view ${v.name}`} onClick={() => void change(() => removeView(lineId, v))}>×</Button>;
          return (
            <li key={v.id} className="flex items-center rounded-md border border-line">
              <Button size="sm" variant="ghost" onClick={() => handle.current?.show({ view: v.view, position: v.position as [number, number, number], target: v.target as [number, number, number] })}>
                {v.name}{v.scope === "line" && <span className="ml-1 text-xs text-ink-muted">for the line</span>}
              </Button>
              {v.scope === "line" ? <Needs action="plant_settings.lines" hide>{remove}</Needs> : remove}
            </li>
          );
        })}
      </ul>
      <div className="flex flex-wrap items-center gap-2">
        <Input aria-label="Name of this view" placeholder="Name of this view" maxLength={60} value={name} onChange={(e) => setName(e.target.value)} className="min-h-11 w-48" />
        <Button size="sm" disabled={!name.trim()} onClick={() => save("mine")}>Save for me</Button>
        <Needs action="plant_settings.lines" hide>
          <Button size="sm" disabled={!name.trim()} onClick={() => save("line")}>Save for the line</Button>
        </Needs>
      </div>
    </details>
  );
}
