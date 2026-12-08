"use client";
/** OEM portal overview: models, publications (drafts and published), team invites, and a field-data teaser. */
import Link from "next/link";
import { useState } from "react";
import {
  Badge, Button, ButtonLink, Card, CardHeader, EmptyState, Field, Input, PageHeader, Select, Skeleton, Stat, Table, Td, Th,
} from "@/components/ui/primitives";
import { ErrorNotice } from "@/components/ui/error-notice";
import { createInvite, createProduct, getFieldStats, listInvites, listProducts, listPublications } from "./api";
import { KIND_LABEL, SEVERITY_LABEL, SEVERITY_TONE } from "./logic";
import type { InviteCreated, Membership, OemRole, Publication } from "./types";
import { useLoad } from "./use-load";

const STATUS_TONE = { draft: "neutral", published: "success", withdrawn: "danger" } as const;

export function PublicationStatus({ p }: { p: Pick<Publication, "status"> }) {
  return <Badge tone={STATUS_TONE[p.status]}>{p.status === "draft" ? "Draft" : p.status === "published" ? "Published" : "Withdrawn"}</Badge>;
}

export function OemDashboard({ m, canWrite }: { m: Membership; canWrite: boolean }) {
  const orgId = m.org.id;
  const products = useLoad(() => listProducts(orgId), [orgId]);
  const pubs = useLoad(() => listPublications(orgId), [orgId]);
  const stats = useLoad(() => getFieldStats(orgId), [orgId]);
  const published = pubs.data?.items.filter((p) => p.status === "published") ?? [];
  const bulletins = published.filter((p) => p.kind === "service_bulletin");
  const plants = stats.data ? Math.max(0, ...stats.data.items.map((s) => s.plant_count)) : null;

  return (
    <div className="space-y-4">
      <PageHeader eyebrow={`${m.org.name} · ${m.role}`} title="OEM portal"
        description="Publish manuals, fault codes and service bulletins for your models. Plants that run them see them on their lines, labelled as published by you."
        actions={canWrite ? <ButtonLink href="/oem/publications/new" variant="primary">New publication</ButtonLink> : undefined} />

      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Models" value={products.data ? products.data.length : "…"} />
        <Stat label="Published" value={pubs.data ? published.length : "…"} />
        <Stat label="Active bulletins" value={pubs.data ? bulletins.length : "…"} tone={bulletins.some((b) => b.severity === "urgent") ? "danger" : undefined} />
        <Stat label="Most plants behind a stat" value={plants == null ? "…" : plants || "None yet"} hint="Rows need at least 3 plants" />
      </div>

      <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
        <Card>
          <CardHeader title="Publications" subtitle="Newest first. A new version of a published item reaches plants at once." />
          {pubs.error ? <ErrorNotice error={pubs.error} className="m-4" /> : !pubs.data ? (
            <div className="space-y-2 p-4">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-9" />)}</div>
          ) : pubs.data.items.length === 0 ? (
            <EmptyState title="Nothing published yet" body="Start with the fault-code list of your best-selling model: plants use it at the machine when it stops."
              action={canWrite ? <ButtonLink href="/oem/publications/new" variant="primary">New publication</ButtonLink> : undefined} />
          ) : (
            <>
              <div className="hidden md:block">
                <Table>
                  <thead><tr><Th>Title</Th><Th>Type</Th><Th>Model</Th><Th>Version</Th><Th>Status</Th></tr></thead>
                  <tbody>
                    {pubs.data.items.map((p) => (
                      <tr key={p.id}>
                        <Td><Link href={`/oem/publications/${p.id}`} className="font-medium text-ink hover:text-accent-strong hover:underline">{p.title}</Link></Td>
                        <Td><span className="inline-flex items-center gap-1.5">{KIND_LABEL[p.kind]}{p.severity && <Badge tone={SEVERITY_TONE[p.severity]}>{SEVERITY_LABEL[p.severity]}</Badge>}</span></Td>
                        <Td className="font-mono text-xs">{p.model}</Td>
                        <Td className="tabular-nums">v{p.current_version}</Td>
                        <Td><PublicationStatus p={p} /></Td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
              <ul className="divide-y divide-line md:hidden">
                {pubs.data.items.map((p) => (
                  <li key={p.id} className="px-4 py-3">
                    <Link href={`/oem/publications/${p.id}`} className="block min-h-10 font-medium text-ink">{p.title}</Link>
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-muted">
                      <span>{KIND_LABEL[p.kind]}</span><span className="font-mono">{p.model}</span><span>v{p.current_version}</span>
                      <PublicationStatus p={p} />
                      {p.severity && <Badge tone={SEVERITY_TONE[p.severity]}>{SEVERITY_LABEL[p.severity]}</Badge>}
                    </div>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Card>

        <div className="space-y-4">
          <ProductsCard orgId={orgId} canWrite={canWrite} products={products} />
          {m.role === "owner" && <TeamCard orgId={orgId} />}
        </div>
      </div>
    </div>
  );
}

function ProductsCard({ orgId, canWrite, products }: { orgId: string; canWrite: boolean; products: ReturnType<typeof useLoad<Awaited<ReturnType<typeof listProducts>>>> }) {
  const [model, setModel] = useState("");
  const [family, setFamily] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (!model.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const p = await createProduct(orgId, { model: model.trim(), family: family.trim() || undefined });
      products.setData([...(products.data ?? []), p]);
      setModel("");
      setFamily("");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader title="Models" subtitle="Plants are matched by your name and the model on their machine." />
      <div className="px-4 py-3">
        {products.error ? <ErrorNotice error={products.error} /> : !products.data ? <Skeleton className="h-20" /> :
          products.data.length === 0 ? <p className="text-sm text-ink-muted">No models listed yet. Add the model names exactly as they appear on the nameplate.</p> : (
            <ul className="flex flex-wrap gap-2">
              {products.data.map((p) => (
                <li key={p.id} className="rounded-md border border-line bg-surface-sunken px-2 py-1 text-xs">
                  <span className="font-mono font-medium text-ink">{p.model}</span>{p.family && <span className="ml-1 text-ink-muted">· {p.family}</span>}
                </li>
              ))}
            </ul>
          )}
        {canWrite && (
          <form onSubmit={add} className="mt-3 grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
            <Field label="Model"><Input value={model} onChange={(e) => setModel(e.target.value)} placeholder="FX-400" maxLength={200} required /></Field>
            <Field label="Family"><Input value={family} onChange={(e) => setFamily(e.target.value)} placeholder="Rotary fillers" maxLength={200} /></Field>
            <Button type="submit" disabled={busy || !model.trim()}>Add model</Button>
          </form>
        )}
        {error != null && <ErrorNotice error={error} className="mt-3" />}
      </div>
    </Card>
  );
}

function TeamCard({ orgId }: { orgId: string }) {
  const invites = useLoad(() => listInvites(orgId), [orgId]);
  const [role, setRole] = useState<OemRole>("publisher");
  const [label, setLabel] = useState("");
  const [created, setCreated] = useState<InviteCreated | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function invite(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const c = await createInvite(orgId, role, label.trim());
      setCreated(c);
      setLabel("");
      invites.reload();
    } catch (err) {
      setError(err);
    }
  }

  return (
    <Card>
      <CardHeader title="Team" subtitle="Invite colleagues. Codes are shown once and last 14 days." />
      <div className="space-y-3 px-4 py-3">
        {invites.data && invites.data.length > 0 && (
          <ul className="space-y-1 text-sm">
            {invites.data.map((i) => (
              <li key={i.id} className="flex items-center justify-between gap-2">
                <span className="truncate">{i.label ?? "Invite"} <span className="text-ink-muted">· {i.role}</span></span>
                <Badge tone={i.used ? "success" : "neutral"}>{i.used ? "Joined" : "Open"}</Badge>
              </li>
            ))}
          </ul>
        )}
        <form onSubmit={invite} className="grid gap-2 sm:grid-cols-[1fr_auto_auto] sm:items-end">
          <Field label="Who"><Input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Service engineering" maxLength={200} /></Field>
          <Field label="Role">
            <Select value={role} onChange={(e) => setRole(e.target.value as OemRole)}>
              <option value="publisher">Publisher</option><option value="viewer">Viewer</option><option value="owner">Owner</option>
            </Select>
          </Field>
          <Button type="submit">Create invite</Button>
        </form>
        {created && (
          <div role="status" className="rounded-md border border-info/30 bg-info-soft px-3 py-2 text-sm">
            <p className="font-medium">Send this code to your colleague. It is shown only once.</p>
            <p className="mt-1 break-all font-mono text-xs">{created.code}</p>
            <p className="mt-1 text-xs text-ink-muted">They enter it at {created.signup_path}.</p>
          </div>
        )}
        {error != null && <ErrorNotice error={error} />}
      </div>
    </Card>
  );
}
