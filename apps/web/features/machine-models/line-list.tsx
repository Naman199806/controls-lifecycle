"use client";
/** Line › 3D view (brief 318): which machines have their own model and which are still boxes, each linking to the
 *  machine's "3D model" card. Read-only. */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card } from "@/components/ui/primitives";
import { useLoad } from "../plants/use-load";
import { listModels } from "./api";
import { lineRows } from "./card";

export function LineModels({ machines }: { machines: ReadonlyArray<{ id: string; name: string }> }) {
  const models = useLoad(listModels, []);
  if (models.error != null) return <ErrorNotice error={models.error} className="mt-4" />;
  if (!models.data || !machines.length) return null;
  const rows = lineRows(machines, models.data);
  const own = rows.filter((r) => r.drawn === "model").length;
  return (
    <Card aria-labelledby="line-models-h" data-line-models className="mt-4 px-4 py-3">
      <h2 id="line-models-h" className="text-sm font-semibold text-ink">Machine models</h2>
      <p className="mt-0.5 text-xs text-ink-muted">{own} of {rows.length} machines have their own 3D model; the rest are drawn as simple shapes or plain blocks.</p>
      <ul className="mt-2 grid gap-x-6 sm:grid-cols-2 lg:grid-cols-3">
        {rows.map((r) => (
          <li key={r.id} data-drawn={r.drawn} className="flex min-h-11 items-center justify-between gap-2 border-t border-line text-sm md:min-h-9">
            <Link href={`/machines/${encodeURIComponent(r.id)}#model-3d`} className="truncate text-accent-strong hover:underline">{r.name}</Link>
            <span className="flex shrink-0 gap-1">
              {r.note && <Badge tone={r.note === "failed" ? "danger" : "info"}>{r.note === "failed" ? "Upload failed" : "Converting"}</Badge>}
              <Badge tone={r.drawn === "model" ? "success" : "neutral"}>{r.drawn === "model" ? "3D model" : "Built in"}</Badge>
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}
