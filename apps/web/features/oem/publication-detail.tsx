"use client";
/** One publication: the current body, its versions, and publish / withdraw. */
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, CardHeader, PageHeader, Skeleton, Table, Td, Th } from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { getPublication, publishPublication, withdrawPublication } from "./api";
import { KIND_LABEL, SEVERITY_LABEL, SEVERITY_TONE, reachText } from "./logic";
import { PublicationStatus } from "./oem-dashboard";
import type { BulletinBody, FaultCodeSetBody, ManualBody, Publication, PublicationBody, Reach } from "./types";
import { useLoad } from "./use-load";

export function BodyView({ kind, body }: { kind: Publication["kind"]; body: PublicationBody | null | undefined }) {
  if (!body) return <p className="text-sm text-ink-muted">No content.</p>;
  if (kind === "manual") {
    const b = body as ManualBody;
    return (
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-ink-muted">Link</dt><dd className="break-all"><a href={b.url} target="_blank" rel="noopener noreferrer" className="text-accent-strong underline">{b.url}</a></dd>
        {b.revision && <><dt className="text-ink-muted">Revision</dt><dd>{b.revision}</dd></>}
        {b.pages && <><dt className="text-ink-muted">Pages</dt><dd className="tabular-nums">{b.pages}</dd></>}
      </dl>
    );
  }
  if (kind === "service_bulletin") {
    const b = body as BulletinBody;
    return (
      <div className="space-y-2 text-sm">
        <p className="whitespace-pre-line">{b.summary}</p>
        {b.action && <p className="whitespace-pre-line"><span className="font-medium">What to do: </span>{b.action}</p>}
      </div>
    );
  }
  const codes = (body as FaultCodeSetBody).codes ?? [];
  return (
    <Table>
      <thead><tr><Th>Code</Th><Th>Meaning</Th><Th className="hidden md:table-cell">Causes</Th><Th className="hidden md:table-cell">Remedy</Th></tr></thead>
      <tbody>
        {codes.map((c) => (
          <tr key={c.code}>
            <Td className="whitespace-nowrap font-mono">{c.code}</Td>
            <Td>{c.meaning ?? <span className="text-ink-faint">—</span>}<div className="mt-1 text-xs text-ink-muted md:hidden">{c.remedy}</div></Td>
            <Td className="hidden md:table-cell">{c.causes?.length ? c.causes.join("; ") : <span className="text-ink-faint">—</span>}</Td>
            <Td className="hidden md:table-cell">{c.remedy ?? <span className="text-ink-faint">—</span>}</Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

export function PublicationDetail({ id, canWrite }: { id: string; canWrite: boolean }) {
  const { data, error, setData } = useLoad(() => getPublication(id), [id]);
  const [busy, setBusy] = useState(false);
  const [reach, setReach] = useState<Reach | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setActionError(null);
    try { await fn(); } catch (e) { setActionError(e); } finally { setBusy(false); }
  }

  if (error) return <ErrorNotice error={error} />;
  if (!data) return <Skeleton className="h-64" />;
  const p = data;
  const r = reachText(reach);
  return (
    <div className="space-y-4">
      <PageHeader eyebrow={<Link href="/oem" className="hover:underline">{p.oem_name} · {p.model}</Link>} title={p.title}
        description={`${KIND_LABEL[p.kind]} · version ${p.current_version}`}
        actions={canWrite ? (
          <>
            {p.status === "draft" && <Button variant="primary" disabled={busy} onClick={() => run(async () => { const out = await publishPublication(p.id); setData(out.publication); setReach(out.reach ?? null); })}>Publish</Button>}
            {p.status === "published" && <Button variant="danger" disabled={busy} onClick={() => run(async () => setData(await withdrawPublication(p.id)))}>Withdraw</Button>}
          </>
        ) : undefined} />
      <div className="flex flex-wrap items-center gap-2">
        <PublicationStatus p={p} />
        {p.severity && <Badge tone={SEVERITY_TONE[p.severity]}>{SEVERITY_LABEL[p.severity]}</Badge>}
        <span className="text-xs text-ink-muted">Plants see: &quot;{p.source_label}&quot;</span>
      </div>
      {r && <p role="status" className="rounded-md border border-info/30 bg-info-soft px-3 py-2 text-sm">{r}</p>}
      {actionError != null && <ErrorNotice error={actionError} />}
      <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
        <Card>
          <CardHeader title={`Version ${p.current_version}`} subtitle={p.status === "published" ? "What plants see now" : "Not visible to plants until published"} />
          <div className="px-4 py-3"><BodyView kind={p.kind} body={p.body} /></div>
        </Card>
        <Card className="self-start">
          <CardHeader title="Versions" subtitle="Kept forever; a new version replaces what plants see." />
          <ol className="divide-y divide-line">
            {p.versions.map((v) => (
              <li key={v.version} className="flex items-baseline justify-between gap-3 px-4 py-2 text-sm">
                <span className="font-medium tabular-nums">v{v.version}</span>
                <span className="min-w-0 flex-1 truncate text-ink-muted">{v.notes ?? ""}</span>
                <time className="text-xs text-ink-muted" dateTime={v.created_at}>{new Date(v.created_at).toLocaleDateString("en-GB")}</time>
              </li>
            ))}
          </ol>
        </Card>
      </div>
    </div>
  );
}
