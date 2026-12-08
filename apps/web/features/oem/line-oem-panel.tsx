"use client";
/** Line tab "From the OEM" (brief 100): service bulletins first, then manuals and fault-code sets the machine
 *  builders published for the models on this line. Mounted at /lines/{id}/oem through integration notes. */
import { Badge, Card, CardHeader, EmptyState, Skeleton } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { lineOemPublications } from "./api";
import { KIND_LABEL, SEVERITY_LABEL, SEVERITY_TONE } from "./logic";
import { BodyView } from "./publication-detail";
import type { LinePublication } from "./types";
import { useLoad } from "./use-load";

const SEVERITY_ORDER = { urgent: 0, advisory: 1, info: 2 } as const;

function sortForLine(items: LinePublication[]): LinePublication[] {
  const rank = (i: LinePublication) => (i.publication.kind === "service_bulletin" ? SEVERITY_ORDER[i.publication.severity ?? "info"] : 3);
  return [...items].sort((a, b) => rank(a) - rank(b));
}

export function LineOemPanel({ lineId }: { lineId: string }) {
  const { data, error } = useLoad(() => lineOemPublications(lineId), [lineId]);
  if (error) return <ErrorNotice error={error} />;
  if (!data) return <div className="space-y-3">{[0, 1].map((i) => <Skeleton key={i} className="h-32" />)}</div>;
  if (data.items.length === 0) {
    return <EmptyState title="Nothing from the machine builders yet"
      body="When the builder of a machine on this line publishes a manual, fault codes or a service bulletin for its model, it shows here." />;
  }
  return (
    <div className="space-y-4">
      {sortForLine(data.items).map(({ publication: p, machines }) => (
        <Card key={p.id} className={p.severity === "urgent" ? "border-danger/40" : undefined}>
          <CardHeader
            title={<span className="inline-flex flex-wrap items-center gap-2">{p.title}{p.severity && <Badge tone={SEVERITY_TONE[p.severity]}>{SEVERITY_LABEL[p.severity]}</Badge>}</span>}
            subtitle={<>{KIND_LABEL[p.kind]} · <span className="font-mono">{p.model}</span> · {machines.map((m) => m.name).join(", ")}</>}
            actions={<Badge tone="info">{p.source_label}</Badge>} />
          <div className="px-4 py-3"><BodyView kind={p.kind} body={p.body} /></div>
        </Card>
      ))}
    </div>
  );
}
