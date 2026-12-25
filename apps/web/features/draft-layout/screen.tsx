"use client";
/**
 * /lines/{id}/draft-layout (brief 343): no floor plan, still a map. Put the machines in the order product flows, use the
 * draft, and finish it in the layout editor. Later: check the sizes and places, or trace a photo under it.
 */
import { useParams, useRouter } from "next/navigation";
import { Suspense, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, PageHeader } from "@/components/ui/primitives";
import { PictureUnderlay } from "@/features/layout-import/picture";
import { LineTabs } from "@/features/lines/line-tabs";
import { getLine, getPlant } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { Needs } from "@/features/write-access/needs";
import { API_CONFIGURED } from "@/lib/api";
import { confirmDraft, getDraft, createDraft } from "./api";
import { sizeText, tidyOrder, type Entry, type Status } from "./logic";
import { OrderList } from "./order-list";

const EDIT = "plant_settings.lines";

function Body({ lineId, status, reload }: { lineId: string; status: Status; reload: () => void }) {
  const router = useRouter();
  const editor = `/lines/${encodeURIComponent(lineId)}/layout-editor`;
  const [order, setOrder] = useState<Entry[]>(() => tidyOrder(status.order as Entry[]));
  const [again, setAgain] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const run = async (what: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try { await what(); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  const use = () => run(async () => { await createDraft(lineId, order); router.push(editor); });

  if (status.machines.length === 0) {
    return <EmptyState title="No machines on this line yet" body="Add or import the line's machines, then come back to draft its map."
      action={<ButtonLink href={`/lines/${encodeURIComponent(lineId)}/setup`}>Add machines</ButtonLink>} />;
  }
  if (status.has_drawing && !status.made) {
    return <EmptyState title="This line already has a drawing" body="A draft never replaces a drawing made by hand or from a floor plan."
      action={<ButtonLink href={editor}>Open the layout editor</ButtonLink>} />;
  }
  const draft = status.published_not_to_scale || status.newest_not_to_scale;
  const ordering = !status.made || again;
  return (
    <div className="space-y-3">
      {error != null && <ErrorNotice error={error} />}
      {status.made && (
        <Card className="space-y-2 p-4 text-sm text-ink" data-testid="draft-state">
          <p>
            {draft ? <><strong>Draft: not to scale.</strong> Finish it in the layout editor, then confirm the sizes and places here.</>
              : status.confirmed_at ? <>Sizes and places were confirmed{status.confirmed_by_name ? ` by ${status.confirmed_by_name}` : ""}.</>
                : <>A floor plan replaced the draft. Areas, shapes and machine links were kept.</>}
          </p>
          <div className="flex flex-wrap gap-2">
            <ButtonLink href={editor}>Open the layout editor</ButtonLink>
            {draft && (
              <Needs action={EDIT}>
                <Button variant="primary" disabled={busy} onClick={() => run(async () => { await confirmDraft(lineId); reload(); })}>I have checked sizes and places</Button>
              </Needs>
            )}
            {status.can_draft && !again && <Needs action={EDIT}><Button onClick={() => setAgain(true)}>Draw it again from the order</Button></Needs>}
          </div>
        </Card>
      )}
      {ordering ? (
        <Card>
          <CardHeader title="The order product flows" subtitle={`${status.why} Drag a row to move it. ${order.length} machines.`} />
          <OrderList order={order} machines={status.machines} onChange={setOrder} />
          <div className="space-y-2 border-t border-line p-4">
            <p className="text-xs text-ink-muted">Sizes are typical for the kind of machine, not measured. The draft is marked &quot;not to scale&quot; until you confirm it.</p>
            <Needs action={EDIT}><Button variant="primary" disabled={busy} onClick={use}>Use this draft</Button></Needs>
          </div>
        </Card>
      ) : (
        <Card>
          <CardHeader title="Sizes and where they come from" />
          <ul aria-label="Sizes" className="divide-y divide-line">
            {status.machines.map((m) => <li key={m.machine_id} className="px-4 py-2 text-sm text-ink">{m.name}: {sizeText(m)}. <span className="text-ink-muted">{m.source}.</span></li>)}
          </ul>
        </Card>
      )}
      {status.has_drawing && <Needs action={EDIT} block><PictureUnderlay lineId={lineId} onDone={() => router.push(editor)} /></Needs>}
    </div>
  );
}

function Inner() {
  const { id } = useParams<{ id: string }>();
  const [round, setRound] = useState(0);
  const data = useLoad(async () => {
    const line = await getLine(id);
    const [plant, status] = await Promise.all([getPlant(line.plant_id), getDraft(id)]);
    return { line, plant, status };
  }, [id, round]);
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data || data.data.line.id !== id) return <SkeletonRows rows={8} label="Loading the machines" />;
  const { line, plant, status } = data.data;
  return (
    <div className="mx-auto max-w-5xl">
      <Breadcrumbs items={[
        { label: "Plants", href: "/plants" },
        { label: plant.name, href: `/plants/${encodeURIComponent(plant.id)}` },
        { label: line.name, href: `/lines/${encodeURIComponent(line.id)}` },
        { label: "Draft map" },
      ]} />
      <PageHeader eyebrow={line.name} title="Draft map" description="No floor plan needed: the machines in the order product flows make a first drawing."
        actions={!API_CONFIGURED && <Badge tone="info">Sample data</Badge>} />
      <LineTabs lineId={line.id} />
      <Body key={`${id}:${round}`} lineId={id} status={status} reload={() => setRound((n) => n + 1)} />
    </div>
  );
}

export default function DraftLayoutPage() {
  return <Suspense fallback={<SkeletonRows rows={8} />}><Inner /></Suspense>;
}
