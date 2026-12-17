"use client";
/**
 * Living gallery of every primitive and state. Not in the nav: open /design directly.
 * When you add or change a primitive in components/ui, show it here.
 */
import { useState, type ReactNode } from "react";
import { ApiError } from "@/lib/api";
import {
  Badge, Button, ButtonLink, Card, CardHeader, CatalogNo, EmptyState, Field, Input, PageHeader, Select, Skeleton,
  Stat, StatusPill, Table, Td, Th,
} from "@/components/ui/primitives";
import { LIFECYCLE_STATUSES } from "@/components/ui/lifecycle";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { CopyOnce } from "@/components/ui/copy-once";
import { Menu } from "@/components/ui/menu";
import { SectionNav } from "@/components/ui/section-nav";
import { ErrorNotice } from "@/components/ui/error-notice";
import { JobProgress } from "@/components/ui/job-progress";
import { Empty, Loading } from "@/components/ui/states";
import { Wordmark } from "@/components/shell/wordmark";
import { DashboardSkeleton, FirstRunCard } from "@/components/dashboard/dashboard-view";
import { useTenant } from "@/features/tenants/tenant-provider";
import { canManageMembers } from "@/features/tenants/logic";
import { PrimitiveGuide } from "./primitive-guide";

function Section({ id, title, note, children }: { id: string; title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-20 border-t border-line pt-6">
      <h2 className="text-sm font-semibold text-ink">{title}</h2>
      {note && <p className="mt-0.5 text-xs text-ink-muted">{note}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Swatch({ cls, name }: { cls: string; name: string }) {
  return (
    <div className="flex items-center gap-2">
      <span className={`size-8 shrink-0 rounded-md border border-line ${cls}`} />
      <code className="font-mono text-xs text-ink-muted">{name}</code>
    </div>
  );
}

const ROWS = [
  { name: "Local", cat: "1756-L61", vendor: "Rockwell Automation", status: "discontinued", spare: false },
  { name: "ENET_1", cat: "1756-ENBT", vendor: "Rockwell Automation", status: "end_of_life", spare: true },
  { name: "CPU_315", cat: "6ES7 315-2AH14-0AB0", vendor: "Siemens", status: "active_mature", spare: true },
  { name: "Q_CPU", cat: "Q03UDECPU", vendor: "Mitsubishi Electric", status: "unknown", spare: false },
];

const SECTIONS = [
  ["primitives", "Primitives"], ["tokens", "Tokens"], ["type", "Type"], ["buttons", "Buttons"], ["status", "Status"], ["data", "Stats and cards"],
  ["table", "Table"], ["forms", "Form fields"], ["states", "List states"], ["trust", "Trust labels"], ["helpers", "Helpers"],
] as const;

export default function DesignGallery() {
  const { active } = useTenant();
  const [showKey, setShowKey] = useState(true);
  const [density, setDensity] = useState<"comfortable" | "compact">("comfortable");
  const apiError = new ApiError("PARSER_L5X_INVALID", "The file is not a valid L5X export.", 422, "0193f2c4-7a1e-7c3b-9d2e-5f6a7b8c9d0e");

  if (!canManageMembers(active?.role)) {
    return <EmptyState title="The style guide is for admins" body="Ask a workspace admin if you need to see the design system." />;
  }
  return (
    <div className="space-y-8 pb-16" data-density={density === "compact" ? "compact" : undefined}>
      <PageHeader eyebrow="Internal" title="Design system" description="Every Racklore primitive and state in one place, light and dark. Rules live in docs/design-system.md."
        actions={<Button aria-pressed={density === "compact"} onClick={() => setDensity(density === "compact" ? "comfortable" : "compact")}>{density === "compact" ? "Compact density" : "Comfortable density"}</Button>} />
      <nav aria-label="Sections" className="-mt-4 flex flex-wrap gap-1.5">
        {SECTIONS.map(([id, label]) => (
          <a key={id} href={`#${id}`} className="rounded-full border border-line bg-surface px-2.5 py-1 text-xs text-ink-muted hover:border-line-strong hover:text-ink">{label}</a>
        ))}
      </nav>

      <Section id="primitives" title="Primitives" note="Each one in its states, light and dark. Copy the usage; follow the do and don't.">
        <PrimitiveGuide />
      </Section>

      <Section id="tokens" title="Tokens" note="Semantic names only. Raw palette classes are not allowed.">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Swatch cls="bg-canvas" name="canvas" />
          <Swatch cls="bg-surface" name="surface" />
          <Swatch cls="bg-surface-sunken" name="surface-sunken" />
          <Swatch cls="bg-sidebar" name="sidebar" />
          <Swatch cls="bg-line" name="line" />
          <Swatch cls="bg-line-strong" name="line-strong" />
          <Swatch cls="bg-ink" name="ink" />
          <Swatch cls="bg-ink-muted" name="ink-muted" />
          <Swatch cls="bg-ink-faint" name="ink-faint" />
          <Swatch cls="bg-accent" name="accent" />
          <Swatch cls="bg-accent-strong" name="accent-strong" />
          <Swatch cls="bg-accent-soft" name="accent-soft" />
          <Swatch cls="bg-status-active" name="status-active" />
          <Swatch cls="bg-status-mature" name="status-mature" />
          <Swatch cls="bg-status-eol" name="status-eol" />
          <Swatch cls="bg-status-discontinued" name="status-discontinued" />
          <Swatch cls="bg-status-unknown" name="status-unknown" />
          <Swatch cls="bg-info" name="info" />
          <Swatch cls="bg-danger" name="danger" />
          <Swatch cls="bg-success" name="success" />
          <Swatch cls="bg-status-running" name="status-running" />
          <Swatch cls="bg-status-stopped" name="status-stopped" />
          <Swatch cls="bg-status-idle" name="status-idle" />
          <Swatch cls="bg-status-warning" name="status-warning" />
          <Swatch cls="bg-focus" name="focus" />
        </div>
      </Section>

      <Section id="type" title="Type" note="Inter for UI, JetBrains Mono for catalog numbers, IDs, firmware and addresses. Base 14px, tabular numbers.">
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-6"><Wordmark size="lg" /><span className="rounded-md bg-sidebar px-3 py-2"><Wordmark tone="light" /></span></div>
          <p className="text-xl font-semibold tracking-tight">Page title, text-xl semibold</p>
          <p className="text-sm font-semibold">Section title, text-sm semibold</p>
          <p className="text-sm">Body text. Controls engineers scan dense lists of parts and need to see risk fast.</p>
          <p className="text-sm text-ink-muted">Muted text for secondary details.</p>
          <p className="text-xs font-semibold text-ink-muted">Table header</p>
          <p className="font-mono text-sm">1756-L61 · 192.168.1.11 · fw 20.011</p>
        </div>
      </Section>

      <Section id="buttons" title="Buttons" note="Verbs, sentence case. One primary per screen.">
        <div className="space-y-3">
          {(["md", "sm"] as const).map((size) => (
            <div key={size} className="flex flex-wrap items-center gap-2">
              <Button variant="primary" size={size}>Upload file</Button>
              <Button size={size}>Export CSV</Button>
              <Button variant="ghost" size={size}>Cancel</Button>
              <Button variant="danger" size={size}>Remove member</Button>
              <Button variant="primary" size={size} disabled>Disabled</Button>
              <ButtonLink href="/design#buttons" size={size}>Link button</ButtonLink>
              <span className="text-xs text-ink-faint">{size}</span>
            </div>
          ))}
        </div>
      </Section>

      <Section id="status" title="Lifecycle status and badges" note="The pill always has text; color is never the only signal.">
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2">{LIFECYCLE_STATUSES.map((s) => <StatusPill key={s} status={s} />)}</div>
          <div className="flex flex-wrap gap-2">
            <StatusPill status="End-of-Life" /><StatusPill status="obsolete" /><StatusPill status={null} /><StatusPill status="active" label="Active (since 2019)" />
            <span className="text-xs text-ink-faint">free text mapped by toLifecycleStatus</span>
          </div>
          <div className="flex flex-wrap gap-2">
            <Badge>Neutral</Badge><Badge tone="accent">Accent</Badge><Badge tone="success">Spare on shelf</Badge>
            <Badge tone="danger">No spare</Badge><Badge tone="info">Sample data</Badge>
          </div>
          <p className="text-sm">Catalog number: <CatalogNo>1756-OB16E</CatalogNo></p>
        </div>
      </Section>

      <Section id="data" title="Stats and cards">
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Stat label="Devices tracked" value={128} hint="12 machines in 2 plants" />
          <Stat label="End of Life" value={9} tone="accent" hint="Plan a migration" />
          <Stat label="Discontinued" value={4} tone="danger" hint="No longer sold by the vendor" />
          <Stat label="No spare on shelf" value={17} hint="Nothing matching in the storeroom" />
        </div>
        <Card className="mt-4">
          <CardHeader title="Card header" subtitle="Optional subtitle" actions={<Button size="sm">Action</Button>} />
          <p className="px-4 py-3 text-sm text-ink-muted">Card body, padding px-4 py-3.</p>
        </Card>
      </Section>

      <Section id="table" title="Table" note="Risk first: StatusPill in the first visible columns. Below md, rows become stacked cards.">
        <div className="hidden md:block">
          <Table>
            <thead><tr><Th>Device</Th><Th>Status</Th><Th>Catalog #</Th><Th>Vendor</Th><Th className="text-right">Spare</Th></tr></thead>
            <tbody>
              {ROWS.map((r) => (
                <tr key={r.name} className="hover:bg-surface-sunken/60">
                  <Td className="font-medium">{r.name}</Td><Td><StatusPill status={r.status} /></Td>
                  <Td><CatalogNo>{r.cat}</CatalogNo></Td><Td className="text-ink-muted">{r.vendor}</Td>
                  <Td className="text-right">{r.spare ? <Badge tone="success">On shelf</Badge> : <Badge tone="danger">No spare</Badge>}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
        <ul className="space-y-2 md:hidden">
          {ROWS.map((r) => (
            <li key={r.name}>
              <Card className="px-4 py-3">
                <div className="flex items-center justify-between gap-2"><span className="font-medium">{r.name}</span><StatusPill status={r.status} /></div>
                <div className="mt-1 flex items-center justify-between gap-2 text-xs text-ink-muted">
                  <CatalogNo>{r.cat}</CatalogNo>{r.spare ? <Badge tone="success">On shelf</Badge> : <Badge tone="danger">No spare</Badge>}
                </div>
              </Card>
            </li>
          ))}
        </ul>
      </Section>

      <Section id="forms" title="Form fields" note="Every input has a label. Focus ring is the accent.">
        <div className="grid max-w-3xl gap-4 md:grid-cols-2">
          <Field label="Plant name" hint="Shown in breadcrumbs and reports."><Input placeholder="Akron Assembly" /></Field>
          <Field label="Vendor">
            <Select defaultValue="Rockwell Automation">
              <option>Rockwell Automation</option><option>Siemens</option><option>Mitsubishi Electric</option>
            </Select>
          </Field>
          <Field label="Catalog number" hint="Required."><Input aria-invalid defaultValue="1756-" className="font-mono" /></Field>
          <Field label="Site code (disabled)"><Input disabled defaultValue="AKR" /></Field>
        </div>
      </Section>

      <Section id="states" title="List states" note="Every list has four: loading skeleton, empty, error with request ID, data.">
        <div className="grid gap-4 lg:grid-cols-2">
          <div><p className="mb-2 text-xs font-medium text-ink-muted">Loading</p>
            <Card className="space-y-3 px-4 py-3">{[0, 1, 2].map((i) => <div key={i} className="flex items-center gap-3"><Skeleton className="h-4 flex-1" /><Skeleton className="h-5 w-20 rounded-full" /></div>)}</Card>
          </div>
          <div><p className="mb-2 text-xs font-medium text-ink-muted">Empty</p>
            <EmptyState title="No machines on this line yet" body="Add a machine, then upload its controller project to list its devices."
              action={<Button variant="primary">Add machine</Button>} />
          </div>
          <div><p className="mb-2 text-xs font-medium text-ink-muted">Error</p><ErrorNotice error={apiError} /></div>
          <div className="space-y-2"><p className="text-xs font-medium text-ink-muted">Legacy helpers</p>
            <Loading label="Loading devices…" /><Empty>No storeroom items imported.</Empty>
          </div>
        </div>
        <p className="mb-2 mt-6 text-xs font-medium text-ink-muted">Dashboard: loading and first run</p>
        <div className="grid gap-4 xl:grid-cols-2"><DashboardSkeleton /><FirstRunCard /></div>
      </Section>

      <Section id="trust" title="Trust labels" note="Rules decide; AI proposes. The UI never calls an AI result compatible or safe to install.">
        <div className="grid gap-4 md:grid-cols-2">
          <Card className="px-4 py-3">
            <div className="flex items-center gap-2"><Badge tone="success">Rule verdict</Badge><span className="text-sm font-medium">Drop-in replacement</span></div>
            <p className="mt-1 text-xs text-ink-muted">Same catalog number and series. Source: <a className="underline hover:text-ink" href="#trust">Rule MOCK-CAT-000</a></p>
          </Card>
          <Card className="px-4 py-3">
            <div className="flex flex-wrap items-center gap-2"><Badge tone="accent">AI suggestion · needs review</Badge><span className="text-xs text-ink-muted">Confidence 81%</span></div>
            <p className="mt-1 text-sm">Proposed status <StatusPill status="end_of_life" /> for <CatalogNo>6ES7 315-2AH14-0AB0</CatalogNo></p>
            <p className="mt-1 text-xs text-ink-muted">Source: <a className="underline hover:text-ink" href="#trust">example.com/pm/6es7315</a></p>
          </Card>
        </div>
      </Section>

      <Section id="navigation" title="Navigation" note="Hubs show at most six sections; the active one's pages are pills. Menus open with Enter or ArrowDown, Escape returns focus.">
        <div className="space-y-4">
          <SectionNav label="Example sections" active={{ section: "run", sub: "shift" }} badges={{ improve: "3" }} sections={[
            { key: "overview", label: "Overview", href: "/design", subs: [] },
            { key: "run", label: "Run", href: "/design", subs: [
              { key: "live", label: "Live", href: "/design" }, { key: "shift", label: "Shift report", href: "/design" }, { key: "meeting", label: "Daily meeting", href: "/design" }] },
            { key: "improve", label: "Improve", href: "/design", subs: [] },
          ]} />
          <div className="flex flex-wrap items-center gap-3">
            <Menu label="More actions" buttonLabel={<span className="text-sm">More</span>}
              buttonClassName="h-9 border border-line bg-surface px-3 font-medium text-ink shadow-card"
              items={[{ label: "Export report", href: "/design" }, { label: "HMI view", href: "/design" }, { separator: true }, { label: "Disabled action", onSelect: () => {}, disabled: true }]} />
            <Menu label="Switch line" heading="Lines" buttonClassName="h-8 w-7 text-ink-muted"
              items={[{ label: "Filler line 1", href: "/design", current: true }, { label: "Packaging line 2", href: "/design" }]} />
          </div>
        </div>
      </Section>

      <Section id="helpers" title="Helpers">
        <div className="space-y-4">
          <Breadcrumbs items={[{ label: "Akron Assembly", href: "/design" }, { label: "Filler line 1", href: "/design" }, { label: "Filler PLC cell" }]} />
          <div className="flex flex-wrap gap-6"><JobProgress state="queued" /><JobProgress state="running" /><JobProgress state="succeeded" /><JobProgress state="failed" /></div>
          {showKey
            ? <CopyOnce label="New API key" value="rk_demo_not_a_real_key" warning="This key is shown once. Store it in your secrets manager." onDone={() => setShowKey(false)} />
            : <Button size="sm" onClick={() => setShowKey(true)}>Show CopyOnce again</Button>}
        </div>
      </Section>
    </div>
  );
}
