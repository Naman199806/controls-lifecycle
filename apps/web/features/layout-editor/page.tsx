"use client";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { peek } from "@/features/add-files/handoff";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, PageHeader } from "@/components/ui/primitives";
import { accessForPath } from "@/features/access/logic";
import { useAccessView } from "@/features/access/store";
import { loadPending } from "@/features/layout-import/logic";
import { ImportScreen } from "@/features/layout-import/screen";
import { sampleCount } from "@/features/line-map/use-line-map";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { openEditor } from "./api";
import { LayoutEditor } from "./editor";

/** Loads afresh each time it is shown, so coming back from the import opens the version that was just saved. */
function EditorPane({ lineId, lineName, sample, onImport }: { lineId: string; lineName: string; sample: number; onImport: () => void }) {
  const data = useLoad(() => openEditor(lineId, sample), [lineId, sample]);
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={8} label="Loading the layout" />;
  return <LayoutEditor lineId={data.data.lineId} lineName={lineName} initial={data.data} onImport={onImport} />;
}

/** /lines/{id}/layout-editor (brief 311): correct the line's drawing and publish it. */
function LayoutEditorInner() {
  const { id } = useParams<{ id: string }>();
  // Offline build only: ?sample=60 draws that many made-up machines (speed and layout checks).
  const sample = sampleCount(useSearchParams().get("sample"));
  const ctx = useLoad(async () => {
    const line = await getLine(id);
    return { line, plant: await getPlant(line.plant_id) };
  }, [id]);
  const access = useAccessView();
  const readOnly = !!access && accessForPath(`/lines/${id}/layout-editor`, access)?.access === "read-only";
  // Coming back while a large drawing is still being read opens the import again.
  const [choice, setChoice] = useState<boolean | null>(() => (peek("floor_plan") ? true : null));
  // A page the router kept alive is shown again without new state: a floor plan handed to it still opens the import.
  // eslint-disable-next-line react-hooks/set-state-in-effect -- once per showing, from outside React
  useEffect(() => { if (peek("floor_plan")) setChoice(true); }, []);
  const importing = !readOnly && (choice ?? (typeof window !== "undefined" && loadPending(id, window.localStorage) !== null));

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <SkeletonRows rows={6} label="Loading line" />;
  const { line, plant } = ctx.data;
  return (
    <div>
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "Layout editor" },
      ]} />
      <PageHeader eyebrow={line.name} title="Layout editor"
        description="Put the machines where they stand, then publish."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
            {!readOnly && <Button size="sm" onClick={() => setChoice(!importing)}>{importing ? "Back to the editor" : "Import floor plan"}</Button>}
          </div>
        } />
      <LineTabs lineId={line.id} />
      {importing ? <ImportScreen key={id} lineId={id} onDone={() => setChoice(false)} /> : <EditorPane key={id} lineId={id} lineName={line.name} sample={sample} onImport={() => setChoice(true)} />}
    </div>
  );
}

export default function LayoutEditorPage() {
  return <Suspense fallback={<SkeletonRows rows={6} />}><LayoutEditorInner /></Suspense>;
}
