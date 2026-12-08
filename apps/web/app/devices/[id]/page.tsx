"use client";
import { SeenInWalkdown } from "@/features/walkdown/seen-in-walkdown";
import { PartAvailability } from "@/features/parts/part-availability";
import { ShelfCount } from "@/features/parts/shelf-count";
import { FailureHistory } from "@/features/work-orders/failure-history";
import Link from "next/link";
import { Suspense, useState, type ReactNode } from "react";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { useResult, loadItems } from "@/lib/store";
import { Copilot } from "@/features/copilot/copilot";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import {
  Badge, ButtonLink, Card, CardHeader, EmptyState, Skeleton, Stat, StatusPill,
} from "@/components/ui/primitives";
import { ReplacementCheck } from "@/features/verdict/replacement-check";
import { CandidateCards } from "@/features/verdict/candidate-cards";
import { LifecyclePanel } from "@/features/verdict/lifecycle-panel";
import { currentStatus, pendingSuggestions } from "@/features/verdict/lifecycle-facts";
import { MigrationPlanner } from "@/features/migration/migration-planner";
import { successorsFor } from "@/features/migration/mock-migration";
import { useLoad } from "@/features/plants/use-load";
import { getDevice } from "@/features/plants/api";
import { resolveDeviceRef } from "@/features/plants/device-ref";
import type { Device, Match } from "@/lib/types";
import { Tabs, type TabDef } from "./_components/tabs";
import { findInstallations, findSpares, loadProfile, type Installation } from "./_lib/device-context";

type TabKey = "overview" | "lifecycle" | "replacement" | "migration" | "ask";
const TAB_KEYS: TabKey[] = ["overview", "lifecycle", "replacement", "migration", "ask"];

function SpareSummary({ m }: { m: Match | null }) {
  if (!m) return <span className="text-ink-muted">No Storeroom data</span>;
  if (m.match_type === "exact") {
    return <span className="text-success">{m.qty_available} on shelf{m.bins.length ? ` · bin ${m.bins.join(", ")}` : ""}</span>;
  }
  if (m.match_type === "series_mismatch") {
    return <span className="text-status-eol">Series mismatch: shelf has /{m.mismatch_series.join(", /")}, not a valid spare</span>;
  }
  return <span className="font-medium text-danger">No spare on shelf</span>;
}

function InstallLinks({ installs, d }: { installs: Installation[]; d: Device }) {
  const slot = d.slot != null ? `Slot ${d.slot}` : null;
  const chassis = [d.parent && d.parent !== d.name ? `in ${d.parent}` : null, slot].filter(Boolean).join(" · ");
  if (!installs.length) {
    return <span className="text-ink-muted">Not linked to a machine{chassis ? ` · ${chassis}` : ""}</span>;
  }
  return (
    <span className="flex flex-col gap-0.5">
      {installs.map((x) => (
        <span key={x.stored.id}>
          <Link className="font-medium text-ink underline underline-offset-2 hover:text-accent-strong" href={`/machines/${encodeURIComponent(x.machine.id)}`}>{x.machine.name}</Link>
          <span className="text-ink-muted"> · </span>
          <Link className="text-ink-muted underline underline-offset-2 hover:text-ink" href={`/lines/${encodeURIComponent(x.line.id)}`}>{x.line.name}</Link>
          {chassis && <span className="text-ink-muted"> · {chassis}</span>}
        </span>
      ))}
    </span>
  );
}

function Row({ k, children, mono }: { k: string; children: ReactNode; mono?: boolean }) {
  return (
    <div className="grid grid-cols-[8.5rem_1fr] gap-2 border-b border-line px-4 py-2 last:border-b-0 sm:grid-cols-[10rem_1fr]">
      <dt className="text-xs font-medium text-ink-muted">{k}</dt>
      <dd className={mono ? "font-mono text-[13px] text-ink" : "text-ink"}>{children}</dd>
    </div>
  );
}

function PageSkeleton() {
  return (
    <div aria-label="Loading device" className="grid gap-4">
      <Skeleton className="h-4 w-40" /><Skeleton className="h-8 w-72" /><Skeleton className="h-4 w-96 max-w-full" />
      <Skeleton className="mt-4 h-10 w-full" />
      <div className="grid gap-4 md:grid-cols-3"><Skeleton className="h-20" /><Skeleton className="h-20" /><Skeleton className="h-20" /></div>
    </div>
  );
}

function DeviceDetailInner() {
  const { id } = useParams<{ id: string }>();
  const ref = decodeURIComponent(id);
  // /devices/<stored device id>; older links that carry a tag name still resolve by name.
  const resolved = useLoad(() => resolveDeviceRef(ref, getDevice), [ref]);
  const refReady = resolved.data != null || resolved.error != null;
  const stored = resolved.data?.stored ?? null;
  const name = resolved.data?.name ?? ref;
  const { result: session, ready: sessionReady } = useResult();
  const ready = sessionReady && refReady;
  // The stored device is the one the link points at; keep the session's copy when it is the same part.
  const result = stored && !session.devices.some((x) => x.name === stored.device.name && x.catalog_number === stored.device.catalog_number)
    ? { ...session, devices: [stored.device, ...session.devices] } : session;
  const [items] = useState(() => (typeof window === "undefined" ? [] : loadItems()));
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const raw = search.get("tab") as TabKey | null;
  const tab: TabKey = raw && TAB_KEYS.includes(raw) ? raw : "overview";
  const [visited, setVisited] = useState<Set<TabKey>>(() => new Set([tab]));

  const d = ready ? result.devices.find((x) => x.name === name) : undefined;
  const ctx = useLoad(async () => {
    if (!d) return null;
    const installs = await findInstallations(d);
    return { installs, spares: await findSpares(d, installs, items) };
  }, [d?.name, d?.catalog_number, ready]);
  const profile = useLoad(async () => (d ? loadProfile(d) : null), [d?.catalog_number, ready]);

  if (!ready) return <PageSkeleton />;
  if (!d) {
    return (
      <EmptyState title={`Device “${name}” not found`}
        body="It is not in the installed base loaded for this session. Upload a controller file or pick a device from the list."
        action={<ButtonLink href="/installed-base">Back to installed base</ButtonLink>} />
    );
  }

  function select(k: TabKey) {
    setVisited((v) => (v.has(k) ? v : new Set(v).add(k)));
    const p = new URLSearchParams(search.toString());
    if (k === "overview") p.delete("tab"); else p.set("tab", k);
    const qs = p.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }

  const facts = profile.data?.facts ?? null;
  const status = facts ? currentStatus(facts) : null;
  const aiCount = facts ? pendingSuggestions(facts) : 0;
  const installs = ctx.data?.installs ?? [];
  const first = installs[0];
  const description = profile.data?.description;
  const successors = successorsFor(d.catalog_number);
  const others = result.devices.filter((x) => x !== d);

  const tabs: TabDef<TabKey>[] = [
    { key: "overview", label: "Overview" },
    { key: "lifecycle", label: "Lifecycle", badge: facts?.length || null },
    { key: "replacement", label: "Replacement", badge: 1 + successors.length },
    { key: "migration", label: "Migration plan" },
    { key: "ask", label: "Ask" },
  ];
  const panel = (k: TabKey, node: ReactNode) => (visited.has(k) || tab === k) && (
    <div key={k} role="tabpanel" id={`dev-panel-${k}`} aria-labelledby={`dev-tab-${k}`} hidden={tab !== k}>{node}</div>
  );

  const fields: [string, string, boolean?][] = [
    ["Catalog number", d.catalog_number, true], ["Raw catalog number", d.raw_catalog_number, true], ["Series", d.series ?? "—", true],
    ["Vendor", d.vendor], ["Firmware", d.firmware ?? "—", true], ["Parent", d.parent ?? "—", true],
    ["Slot", d.slot?.toString() ?? "—", true], ["Address", d.address ?? "—", true], ["Keying", d.keying ?? "—"],
    ["Inhibited", d.inhibited ? "Yes" : "No"],
  ];

  return (
    <div className="mx-auto max-w-[1400px]">
      {first ? (
        <Breadcrumbs items={[
          { label: first.plant.name, href: `/plants/${encodeURIComponent(first.plant.id)}` },
          { label: first.line.name, href: `/lines/${encodeURIComponent(first.line.id)}` },
          { label: first.machine.name, href: `/machines/${encodeURIComponent(first.machine.id)}` },
          { label: d.name },
        ]} />
      ) : (
        <p className="mb-2 text-xs"><Link className="text-ink-muted underline underline-offset-2 hover:text-ink" href="/installed-base">← Installed base</Link></p>
      )}

      <header className="mb-5 grid gap-4 lg:grid-cols-[1fr_auto] lg:items-end">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <h1 className="break-all font-mono text-2xl font-semibold tracking-tight text-ink sm:text-[28px]">{d.catalog_number}</h1>
            {status ? <StatusPill status={status} /> : profile.error ? null : <Skeleton className="h-5 w-24 rounded-full" />}
            {aiCount > 0 && <Badge tone="info">{aiCount} AI suggestion{aiCount === 1 ? "" : "s"} to review</Badge>}
          </div>
          <div className="mt-1.5 text-sm text-ink">
            {description ?? (profile.data ? <span className="text-ink-muted">No description on file</span> : <Skeleton className="inline-block h-4 w-64 align-middle" />)}
          </div>
          <p className="mt-1 text-sm text-ink-muted">
            {d.vendor} · Tag <span className="font-mono text-ink">{d.name}</span>
            {d.firmware && <> · FW <span className="font-mono text-ink">{d.firmware}</span></>}
          </p>
        </div>
        <dl className="grid gap-3 rounded-lg border border-line bg-surface px-4 py-3 text-sm shadow-card sm:grid-cols-2 lg:min-w-[30rem]">
          <div>
            <dt className="text-xs font-medium text-ink-muted">Installed at</dt>
            <dd className="mt-0.5">{ctx.error != null ? <span className="text-danger">Could not load</span> : !ctx.data ? <Skeleton className="h-4 w-40" /> : <InstallLinks installs={installs} d={d} />}</dd>
          </div>
          <div>
            <dt className="text-xs font-medium text-ink-muted">On the shelf</dt>
            <dd className="mt-0.5">{ctx.error != null ? <span className="text-danger">Could not load</span> : !ctx.data ? <Skeleton className="h-4 w-32" />
              : <ShelfCount mode="summary" catalogNumber={d.raw_catalog_number || d.catalog_number} plantId={first?.plant.id} fallback={<SpareSummary m={ctx.data.spares} />} />}</dd>
          </div>
        </dl>
      </header>

      <Tabs idPrefix="dev" tabs={tabs} active={tab} onChange={select} />

      {panel("overview", (
        <div className="grid grid-cols-1 gap-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat label="Lifecycle" value={status ? <StatusPill status={status} /> : "—"} hint={aiCount ? `${aiCount} AI suggestion${aiCount === 1 ? "" : "s"} pending review` : "From confirmed facts only"} />
            <Stat label="On the shelf"
              value={ctx.data ? <ShelfCount catalogNumber={d.raw_catalog_number || d.catalog_number} plantId={first?.plant.id}
                fallback={ctx.data.spares?.match_type === "exact" ? ctx.data.spares.qty_available : 0} /> : "—"}
              hint={ctx.data ? <ShelfCount mode="summary" catalogNumber={d.raw_catalog_number || d.catalog_number} plantId={first?.plant.id}
                fallback={<SpareSummary m={ctx.data.spares} />} /> : "Loading…"} />
            <Stat label="Replacement candidates" value={1 + successors.length} hint={successors.length ? `Successor ${successors.join(", ")}` : "Like-for-like only"} />
          </div>
          {ctx.error != null && <ErrorNotice error={ctx.error} />}
          {ctx.data && (
            <PartAvailability variant="full" catalogNumber={d.raw_catalog_number || d.catalog_number}
              plantId={first?.plant.id ?? null} from="device" deviceId={first?.stored.id ?? null} />
          )}
          {first && <SeenInWalkdown deviceId={first.stored.id} plc={d} />}
          {first && <FailureHistory deviceId={first.stored.id} />}
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader title="Device record" subtitle="As read from the controller project." />
              <dl>{fields.map(([k, v, mono]) => <Row key={k} k={k} mono={mono}>{v}</Row>)}</dl>
            </Card>
            <Card>
              <CardHeader title="Where it is installed" subtitle={installs.length > 1 ? `${installs.length} machines` : undefined} />
              {!ctx.data && ctx.error == null ? (
                <div className="grid gap-2 px-4 py-3"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-4 w-1/2" /></div>
              ) : installs.length ? (
                <dl>
                  {installs.map((x) => (
                    <div key={x.stored.id}>
                      <Row k="Plant"><Link className="underline underline-offset-2" href={`/plants/${encodeURIComponent(x.plant.id)}`}>{x.plant.name}</Link></Row>
                      <Row k="Line"><Link className="underline underline-offset-2" href={`/lines/${encodeURIComponent(x.line.id)}`}>{x.line.name}</Link></Row>
                      <Row k="Machine"><Link className="underline underline-offset-2" href={`/machines/${encodeURIComponent(x.machine.id)}`}>{x.machine.name}</Link></Row>
                    </div>
                  ))}
                  <Row k="Chassis / slot" mono>{[d.parent, d.slot != null ? `slot ${d.slot}` : null].filter(Boolean).join(" · ") || "—"}</Row>
                  {result.controller && <Row k="Controller" mono>{result.controller.name} ({result.controller.processor_type})</Row>}
                </dl>
              ) : (
                <div className="px-4 py-3">
                  <EmptyState title="Not linked to a machine" body="Upload this controller file into a machine to see where the part sits."
                    action={<ButtonLink href="/plants">Open plants</ButtonLink>} />
                </div>
              )}
            </Card>
          </div>
        </div>
      ))}

      {panel("lifecycle", <LifecyclePanel facts={facts} error={profile.error} loading={!profile.data && profile.error == null} />)}

      {panel("replacement", (
        <div className="grid grid-cols-1 gap-4">
          <p className="text-sm text-ink-muted">Each card shows the rule-engine verdict with its cited rule. AI can explain a verdict but never sets one.</p>
          <CandidateCards device={d} controllerFirmware={result.controller?.firmware} devices={[d, ...others]} items={items} />
          <ReplacementCheck key={d.name} device={d} controllerFirmware={result.controller?.firmware} />
        </div>
      ))}

      {panel("migration", <MigrationPlanner key={d.name} device={d} />)}

      {panel("ask", (
        <Copilot devices={[d, ...others]} items={items} scope={`${d.name} · ${d.catalog_number}`} className="max-h-[70vh] max-w-3xl"
          suggestions={[`Is there a spare for ${d.name}?`, `What is the successor for ${d.catalog_number}?`, `What else is in the same chassis as ${d.name}?`]} />
      ))}
    </div>
  );
}

export default function DeviceDetail() {
  return (
    <ErrorBoundary>
      <Suspense fallback={<PageSkeleton />}>
        <DeviceDetailInner />
      </Suspense>
    </ErrorBoundary>
  );
}
