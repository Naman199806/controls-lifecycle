"use client";
/** Line › Engineering › Designs & fixtures (brief 106): the library filtered to designs and fixtures, plus the brief
 *  83 CAD parts on the line's machines, linked (never copied). */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Card, CardHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { getDesigns } from "./api";
import type { LineCtx } from "./engineering-shell";
import { LibraryView } from "./library-view";

export function DesignsView({ ctx }: { ctx: LineCtx }) {
  const d = useLoad(() => getDesigns(ctx.line.id), [ctx.line.id]);
  const names = new Map(ctx.machines.map((m) => [m.id, m.name]));
  return (
    <div className="grid gap-4">
      <LibraryView ctx={ctx} kinds={["design", "fixture"]} title="Designs and fixtures" />
      <Card>
        <CardHeader title="CAD parts on this line" subtitle="Parametric parts made in the CAD workspace. Linked here, kept there." />
        {d.error != null ? <div className="px-4 py-3"><ErrorNotice error={d.error} /></div>
          : !d.data ? <SkeletonRows rows={3} label="Loading CAD parts" />
          : d.data.cad_parts.length === 0 ? <p className="px-4 py-4 text-sm text-ink-muted">No CAD parts on this line&apos;s machines yet. <Link className="text-info underline underline-offset-2" href="/cad/new">Make a part</Link>.</p>
          : (
            <ul className="grid gap-2 px-4 py-3">
              {d.data.cad_parts.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center gap-2 text-sm">
                  <Link className="font-medium hover:underline" href={p.href}>{p.title}</Link>
                  <Badge tone={p.status === "approved" ? "success" : "neutral"}>{p.status}</Badge>
                  <span className="text-ink-muted">{p.machine_id ? names.get(p.machine_id) ?? "" : ""}</span>
                  {p.library_item_id && <Badge tone="info">Also in the library</Badge>}
                </li>
              ))}
            </ul>
          )}
      </Card>
    </div>
  );
}
