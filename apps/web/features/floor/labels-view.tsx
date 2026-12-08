"use client";
/** QR labels of a line (office side): print a sheet (PDF, 2 x 5 per A4 page) for every machine or the ones
 *  picked, revoke a lost label (its code stops working) and reprint one. Labels carry a random code, no ids. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, EmptyState, PageHeader, Skeleton } from "@/components/ui/primitives";
import { listLines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { isMockMode, lineContext, listTags, printLabels, reissueTag, revokeTag } from "./api";
import type { FloorTag } from "./types";

const enc = encodeURIComponent;

export function LinePicker() {
  const data = useLoad(async () => {
    const plants = await listPlants();
    return Promise.all(plants.map(async (p) => ({ plant: p, lines: await listLines(p.id) })));
  }, []);
  return (
    <div className="mx-auto max-w-3xl">
      <PageHeader title="Machine labels" description="Pick a line to print QR labels for its machines. A scan opens the machine's faults, spares and SOPs in the floor app." />
      {data.error != null ? <ErrorNotice error={data.error} /> : !data.data ? <Skeleton className="h-32 w-full" /> : (
        <div className="space-y-4">
          {data.data.filter((x) => x.lines.length).map(({ plant, lines }) => (
            <Card key={plant.id}>
              <CardHeader title={plant.name} />
              <ul className="divide-y divide-line">
                {lines.map((l) => (
                  <li key={l.id}><Link href={`/floor/labels?line=${enc(l.id)}`} className="flex min-h-12 items-center px-4 text-sm font-medium text-ink hover:bg-surface-sunken">{l.name}</Link></li>
                ))}
              </ul>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

export function LabelsView({ lineId }: { lineId: string }) {
  const ctx = useLoad(() => lineContext(lineId), [lineId]);
  const tags = useLoad(() => listTags(lineId), [lineId]);
  const [picked, setPicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  const act = async (fn: () => Promise<string>) => {
    setBusy(true); setError(null); setMsg(null);
    try { setMsg(await fn()); tags.reload(); } catch (e) { setError(e); } finally { setBusy(false); }
  };
  const print = (ids?: string[]) => act(async () => {
    const r = await printLabels(lineId, ids);
    return r.file ? `Downloaded ${r.file} (${r.count} label${r.count === 1 ? "" : "s"}).`
      : `Issued ${r.count} label code${r.count === 1 ? "" : "s"}. In sample mode the PDF sheet is made by the API.`;
  });

  if (ctx.error != null) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <Skeleton className="h-40 w-full" />;
  const { line, plant, machines } = ctx.data;
  const byMachine = new Map<string, FloorTag>((tags.data ?? []).map((t) => [t.machine_id, t]));

  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader eyebrow={`${plant.name} · ${line.name}`} title="Machine labels"
        description="Each label has the machine name and a QR with a random code (no ids). Stick it where maintenance stands. A lost label can be revoked: its code stops working and the next print makes a new one."
        actions={<>
          {isMockMode() && <Badge tone="info">Sample data</Badge>}
          <Button variant="primary" disabled={busy || machines.length === 0} onClick={() => void print()}>Print all labels</Button>
          <Button disabled={busy || picked.length === 0} onClick={() => void print(picked)}>Print selected ({picked.length})</Button>
        </>} />
      {msg && <p role="status" className="mb-3 rounded-md border border-success bg-success-soft px-3 py-2 text-sm text-ink">{msg}</p>}
      {error != null && <ErrorNotice error={error} className="mb-3" />}
      {tags.error != null ? <ErrorNotice error={tags.error} /> : machines.length === 0 ? (
        <EmptyState title="No machines on this line yet" body="Add machines to the line, then print their labels." action={<Link className="text-sm font-semibold underline" href={`/lines/${enc(line.id)}`}>Open the line</Link>} />
      ) : (
        <Card>
          <CardHeader title={`${machines.length} machine${machines.length === 1 ? "" : "s"}`} subtitle="Label 2 x 5 per A4 page. Open /floor on the phone to scan." />
          <ul className="divide-y divide-line" aria-label="Machine labels">
            {[...machines].sort((a, b) => a.name.localeCompare(b.name)).map((m) => {
              const t = byMachine.get(m.id);
              return (
                <li key={m.id} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                  <input type="checkbox" className="size-5" aria-label={`Select ${m.name}`} checked={picked.includes(m.id)}
                    onChange={(e) => setPicked(e.target.checked ? [...picked, m.id] : picked.filter((x) => x !== m.id))} />
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-ink">{m.name}</p>
                    {t ? (
                      <p className="text-xs text-ink-muted">
                        Code <span className="font-mono text-ink" data-testid="label-code">{t.token}</span>
                        {t.printed_at ? ` · printed ${new Date(t.printed_at).toLocaleDateString()}` : ""}
                      </p>
                    ) : <p className="text-xs text-ink-muted">No label yet</p>}
                  </div>
                  {t ? (
                    <>
                      <Link href={`/floor/t/${enc(t.token)}`} className="text-sm font-semibold text-ink underline">Open</Link>
                      <Button size="sm" disabled={busy} onClick={() => void act(async () => { await reissueTag(m.id, line.id); const r = await printLabels(lineId, [m.id]); return `${m.name}: old label revoked, new code issued${r.file ? ` (${r.file})` : ""}. Replace the sticker.`; })}>Reprint</Button>
                      <Button size="sm" variant="danger" disabled={busy} onClick={() => void act(async () => { await revokeTag(t.id); return `${m.name}: label revoked. Its code no longer opens anything.`; })}>Revoke</Button>
                    </>
                  ) : <Badge>Not printed</Badge>}
                </li>
              );
            })}
          </ul>
        </Card>
      )}
    </div>
  );
}
