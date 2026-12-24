"use client";
/**
 * Home for an operator (brief 330): their line, what is stopped right now, and the latest handover. Reads only;
 * nothing here writes to a plant system.
 */
import { useEffect, useState } from "react";
import { Badge, ButtonLink, Card, CardHeader } from "@/components/ui/primitives";
import { PageSkeleton } from "@/components/ui/skeleton";
import { listHandovers } from "@/features/handover/api";
import { statusText } from "@/features/handover/logic";
import type { Handover } from "@/features/handover/types";
import { getLineLive } from "@/features/live/api";
import { loadAllLines } from "@/features/personas/all-lines";
import { stoppedNow } from "@/features/personas/jobs";
import { useT } from "@/lib/i18n/use-locale";

type Live = Awaited<ReturnType<typeof getLineLive>>;

/** undefined: still loading; null: could not be read (said on screen, never shown as "nothing"). */
interface Data { name: string; live?: Live | null; handover?: Handover | "none" | null }

const REFRESH_MS = 30_000;
const time = (iso: string) => new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

export function OperatorHome({ lineId }: { lineId: string | null }) {
  const { t } = useT();
  const [data, setData] = useState<Data | null>(null);

  useEffect(() => {
    if (!lineId) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      const name = (await loadAllLines().catch(() => [])).find((l) => l.id === lineId)?.name ?? "Your line";
      const [status, handover] = await Promise.all([
        getLineLive(lineId, name).catch(() => null),
        listHandovers(lineId).then((p): Handover | "none" => p.items[0] ?? "none", () => null),
      ]);
      if (!live) return;
      setData({ name, live: status, handover });
      timer = setTimeout(load, REFRESH_MS);
    };
    void load();
    return () => { live = false; clearTimeout(timer); };
  }, [lineId]);

  if (!lineId) {
    return (
      <Card className="mx-auto max-w-2xl px-4 py-4" data-testid="operator-home">
        <h1 className="text-lg font-semibold text-ink">No line is set for you yet</h1>
        <p className="mt-1 text-sm text-ink-muted">Ask an owner or admin to choose your line in Settings, under Team.</p>
      </Card>
    );
  }
  if (!data) return <PageSkeleton shape="cards" label="Opening your line" heading />;

  const stopped = stoppedNow(data.live?.machines ?? []);
  const read = data.live?.machines.some((m) => !m.stale && m.state !== "unknown") ?? false;
  const h = data.handover;

  return (
    <div className="mx-auto max-w-2xl space-y-4" data-testid="operator-home">
      <h1 className="text-xl font-semibold tracking-tight text-ink">{data.name}</h1>

      <Card aria-label="Current stop" data-testid="current-stop">
        <CardHeader title="Current stop" />
        {stopped.length > 0 ? (
          <ul className="divide-y divide-line">
            {stopped.map((s) => (
              <li key={s.id} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-2 text-base text-ink">
                <span><span className="font-semibold">{s.name}</span>: {s.reason}</span>
                {s.since && <span className="text-sm text-ink-muted">since {time(s.since)}</span>}
              </li>
            ))}
          </ul>
        ) : (
          <p className="px-4 py-3 text-sm text-ink-muted">
            {data.live === null ? "Live status could not be read. Check the machines."
              : read ? "Nothing is stopped right now." : "No live data from this line right now."}
          </p>
        )}
        <div className="border-t border-line px-4 py-3">
          <ButtonLink href="/floor/stops" variant="primary" className="min-h-11">Give a stop reason</ButtonLink>
        </div>
      </Card>

      <Card aria-label="Handover" data-testid="handover-summary">
        <CardHeader title="Handover"
          actions={h && h !== "none" ? <Badge tone={h.status === "acknowledged" ? "success" : "accent"}>{statusText(h.status, t)}</Badge> : undefined} />
        <p className="px-4 py-3 text-base text-ink">
          {h === null ? "The handover could not be read." : h === "none" || !h ? "No handover for this line yet." : h.summary}
        </p>
        <div className="border-t border-line px-4 py-3">
          <ButtonLink href={`/lines/${encodeURIComponent(lineId)}/shift`} className="min-h-11">Open the handover</ButtonLink>
        </div>
      </Card>
    </div>
  );
}
