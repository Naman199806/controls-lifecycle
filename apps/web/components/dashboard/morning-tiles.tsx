"use client";
/**
 * The dashboard's "morning view" row (brief 90): faulted machines now, open action items and parts with no
 * spare, each linking to the page that shows them. Top loss and top opportunity are the KPI and proposal
 * tiles below it. Every tile loads on its own: a missing service hides a number, never the dashboard.
 */
import Link from "next/link";
import type { ReactNode } from "react";
import { Card, Skeleton, cx } from "@/components/ui/primitives";
import { getLineLive } from "@/features/live/api";
import type { LineLive } from "@/features/live/types";
import { listLines, listMachines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { api, API_CONFIGURED } from "@/lib/api";
import { actionItemsText, faultedNow } from "./morning";

/** Bounded: a home page reads at most this many lines' live status. */
const MAX_LINES = 8;

async function loadLive(): Promise<LineLive[]> {
  const out: LineLive[] = [];
  for (const plant of await listPlants()) {
    for (const line of await listLines(plant.id)) {
      if (out.length >= MAX_LINES) return out;
      const machines = API_CONFIGURED ? undefined : await listMachines(line.id);
      const live = await getLineLive(line.id, line.name, 0, machines).catch(() => null);
      if (live) out.push(live);
    }
  }
  return out;
}

/** Open action items from incident timelines (brief 88). null when that service is not there (yet). */
async function countOpenActionItems(): Promise<{ n: number | null }> {
  if (!API_CONFIGURED) return { n: null };
  try {
    const page = await api.get<{ total?: number; items?: unknown[] }>("/incidents/action-items", { query: { status: "open", limit: 1 } });
    return { n: page.total ?? page.items?.length ?? null };
  } catch {
    return { n: null };
  }
}

function Tile({ label, value, hint, href, tone, testId }: {
  label: string; value: ReactNode; hint: ReactNode; href?: string | null; tone?: "danger"; testId: string;
}) {
  const body = (
    <>
      <div className="text-xs font-medium text-ink-muted">{label}</div>
      <div className={cx("mt-1 text-2xl font-semibold tabular-nums", tone === "danger" ? "text-danger" : "text-ink")}>{value}</div>
      <div className="mt-0.5 truncate text-xs text-ink-faint">{hint}</div>
    </>
  );
  return (
    <Card className="px-4 py-3" data-testid={testId}>
      {href ? <Link href={href} className="block rounded-sm hover:[&_div:first-child]:text-ink hover:[&_div:last-child]:underline">{body}</Link> : body}
    </Card>
  );
}

export function MorningTiles({ tenantKey, noSpare }: { tenantKey: string | null; noSpare: number }) {
  const live = useLoad(loadLive, [tenantKey]);
  const items = useLoad(countOpenActionItems, [tenantKey]);
  const f = live.data ? faultedNow(live.data) : null;
  const open = items.data ? items.data.n : undefined;   // undefined while loading
  return (
    <div data-tour="morning-tiles" className="grid gap-4 sm:grid-cols-3">
      <Tile testId="tile-faulted" label="Faulted now"
        value={live.error != null ? "—" : f ? f.count : <Skeleton className="h-7 w-10" />}
        tone={f && f.count > 0 ? "danger" : undefined}
        hint={live.error != null ? "Live status could not be read" : f ? f.hint : "Reading live status…"}
        href={f?.href} />
      <Tile testId="tile-action-items" label="Open action items"
        value={open === undefined ? <Skeleton className="h-7 w-10" /> : actionItemsText(open)}
        hint={open != null ? "From incident timelines" : open === null ? "Shows once incident timelines are connected" : "Loading…"}
        href={open != null ? "/incidents?status=open" : null} />
      <Tile testId="tile-no-spare" label="Parts at risk with no spare" value={noSpare} tone={noSpare ? "danger" : undefined}
        hint="Nothing matching in the Storeroom · see what to buy first" href="/spares" />
    </div>
  );
}
