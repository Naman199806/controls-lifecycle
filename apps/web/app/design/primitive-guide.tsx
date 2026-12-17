"use client";
/**
 * Brief 248: every primitive in its states, in light and dark, with copy-ready usage and do / don't notes.
 * Each entry renders its specimen twice (data-theme light | dark); the page's density switch applies to both.
 * When you add a primitive to components/ui, add an entry here: the browser spec fails if a listed name is missing.
 */
import { useState, type ReactNode } from "react";
import { Badge, Button, Card, CardHeader, PageHeader, Skeleton, StatusPill } from "@/components/ui/primitives";
import { MetricCard, NextStep, StatusDot } from "@/components/ui/page-parts";
import { Menu } from "@/components/ui/menu";
import { Dialog } from "@/components/ui/dialog";
import { Combobox, type Option } from "@/components/ui/combobox";
import { Tabs } from "@/components/ui/tabs";

const OPTIONS: Option[] = [
  { id: "a", label: "Filler line 1", detail: "Running", hint: "12" },
  { id: "b", label: "Packaging line 2", detail: "Stopped 14 min", hint: "9" },
  { id: "c", label: "Palletizer", detail: "Idle", hint: "4" },
];

function Both({ children }: { children: ReactNode }) {
  return (
    <div className="grid gap-3 lg:grid-cols-2 [&>*]:min-w-0">
      {(["light", "dark"] as const).map((theme) => (
        <div key={theme} data-theme={theme} className="rounded-lg border border-line bg-canvas p-4 text-sm text-ink">
          <p className="mb-3 text-xs font-medium text-ink-muted">{theme === "light" ? "Light" : "Dark"}</p>
          <div className="space-y-3">{children}</div>
        </div>
      ))}
    </div>
  );
}

function Entry({ name, use, code, doIt, dont, children }: {
  name: string; use: string; code: string; doIt: string; dont: string; children: ReactNode;
}) {
  const [copied, setCopied] = useState(false);
  return (
    <section id={`p-${name.toLowerCase()}`} data-primitive={name} className="scroll-mt-20 space-y-3 border-t border-line pt-6">
      <div>
        <h3 className="text-base font-semibold text-ink">{name}</h3>
        <p className="mt-0.5 text-sm text-ink-muted">{use}</p>
      </div>
      <Both>{children}</Both>
      <div className="grid gap-3 lg:grid-cols-[2fr_1fr_1fr] [&>*]:min-w-0">
        <div className="relative">
          <pre tabIndex={0} className="overflow-x-auto rounded-lg border border-line bg-surface-sunken p-3 pr-20 font-mono text-xs text-ink"><code>{code}</code></pre>
          <Button size="sm" className="absolute right-2 top-2" aria-label={`Copy ${name} usage`}
            onClick={() => { void navigator.clipboard?.writeText(code); setCopied(true); setTimeout(() => setCopied(false), 1500); }}>
            {copied ? "Copied" : "Copy"}
          </Button>
        </div>
        <p className="rounded-lg border border-line border-l-4 border-l-status-running bg-surface p-3 text-sm"><span className="font-medium text-ink">Do. </span><span className="text-ink-muted">{doIt}</span></p>
        <p className="rounded-lg border border-line border-l-4 border-l-status-stopped bg-surface p-3 text-sm"><span className="font-medium text-ink">Don&apos;t. </span><span className="text-ink-muted">{dont}</span></p>
      </div>
    </section>
  );
}

export const PRIMITIVE_NAMES = ["Button", "Badge", "Card", "PageHeader", "Tabs", "Menu", "Dialog", "Combobox", "Skeleton", "NextStep", "MetricCard"] as const;

export function PrimitiveGuide() {
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);
  return (
    <div className="space-y-8">
      <Entry name="Button" use="One primary action per screen. Verbs, sentence case."
        code={`<Button variant="primary">Upload file</Button>\n<Button>Export CSV</Button>\n<Button variant="danger">Remove member</Button>`}
        doIt="Name the action: Upload file, Confirm handover. Keep targets 40 px tall on a phone."
        dont="Put two primary buttons side by side, or label one OK.">
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary">Upload file</Button><Button>Export CSV</Button><Button variant="ghost">Cancel</Button><Button variant="danger">Remove member</Button>
          <Button variant="primary" disabled>Disabled</Button><Button size="sm">Small</Button>
        </div>
      </Entry>

      <Entry name="Badge" use="A short state or label beside a name. Status colours come in pairs with words."
        code={`<Badge tone="success">On shelf</Badge>\n<StatusPill status="end_of_life" />\n<StatusDot state="running" label="Running" />`}
        doIt="Say what it means in the badge itself: On shelf, No spare."
        dont="Use colour alone, or stack more than three badges in one row.">
        <div className="flex flex-wrap items-center gap-2">
          <Badge>Neutral</Badge><Badge tone="accent">Needs review</Badge><Badge tone="success">On shelf</Badge><Badge tone="danger">No spare</Badge><Badge tone="info">Sample data</Badge>
          <StatusPill status="active" /><StatusPill status="end_of_life" /><StatusPill status="discontinued" />
        </div>
        <div className="flex flex-wrap items-center gap-4">
          <StatusDot state="running" label="Running" /><StatusDot state="stopped" label="Stopped" /><StatusDot state="idle" label="Idle" /><StatusDot state="unknown" label="Unknown" />
        </div>
      </Entry>

      <Entry name="Card" use="A bounded group on the canvas. One padding, one border, resting elevation."
        code={`<Card>\n  <CardHeader title="Open work" subtitle="This week" actions={<Button size="sm">Add</Button>} />\n  <p className="px-4 py-3">...</p>\n</Card>`}
        doIt="Use a Card for one group of related facts."
        dont="Nest cards, or add a coloured edge. The andon stripe is for real machine state only.">
        <Card><CardHeader title="Open work" subtitle="This week" actions={<Button size="sm">Add</Button>} /><p className="px-4 py-3 text-ink-muted">Card body with the standard padding.</p></Card>
        <Card className="andon andon-stop"><p className="px-4 py-3 text-ink">Stopped line: the andon stripe.</p></Card>
      </Entry>

      <Entry name="PageHeader" use="Title, one line on why the page exists, the primary action on the right. Breadcrumbs sit above it in the context bar."
        code={`<PageHeader title="Work orders" description="Everything open on your lines." actions={<Button variant="primary">New ticket</Button>} />`}
        doIt="Write the description as one plain sentence."
        dont="Build a custom header row, or put three actions in it. Extra actions go in a Menu.">
        <div className="[&_[data-page-header]]:mb-0"><PageHeader title="Work orders" description="Everything open on your lines, newest first." actions={<Button variant="primary">New ticket</Button>} /></div>
      </Entry>

      <Entry name="Tabs" use="Views of the same thing on one page. Arrow keys move, Home and End jump."
        code={`<Tabs label="Machine views" items={[{ value: "overview", label: "Overview", panel: <Overview /> }, { value: "parts", label: "Parts", count: 12, panel: <Parts /> }]} />`}
        doIt="Keep labels to one or two words."
        dont="Use tabs to move between pages. That is SectionNav.">
        <Tabs label="Machine views" items={[
          { value: "overview", label: "Overview", panel: <p className="text-ink-muted">Overview panel</p> },
          { value: "parts", label: "Parts", count: 12, panel: <p className="text-ink-muted">Parts panel</p> },
          { value: "history", label: "History", panel: <p className="text-ink-muted">History panel</p> },
        ]} />
      </Entry>

      <Entry name="Menu" use="Secondary actions behind one button. Enter or ArrowDown opens, Escape returns focus."
        code={`<Menu label="More actions" buttonLabel="More" items={[{ label: "Export report", onSelect }, { separator: true }, { label: "Archive", onSelect }]} />`}
        doIt="Keep it to the actions that are not the primary one."
        dont="Hide the primary action in a menu.">
        <Menu label="More actions" buttonLabel={<span className="text-sm">More</span>} buttonClassName="h-9 border border-line bg-surface px-3 font-medium text-ink shadow-card"
          items={[{ label: "Export report", onSelect: () => {} }, { label: "HMI view", onSelect: () => {} }, { separator: true }, { label: "Disabled action", onSelect: () => {}, disabled: true }]} />
      </Entry>

      <Entry name="Dialog" use="A decision or a short form that needs full attention. Focus is trapped; Escape closes."
        code={`<Dialog open={open} onOpenChange={setOpen} title="Assign work order" description="Pick who takes it.">...</Dialog>`}
        doIt="Title it with the action. Put the primary button last."
        dont="Open a dialog from a dialog, or use one for a message that needs no decision.">
        <Button onClick={() => setOpen(true)}>Open dialog</Button>
        <Dialog open={open} onOpenChange={setOpen} title="Assign work order" description="Pick who takes it.">
          <div className="flex justify-end gap-2"><Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button><Button variant="primary" onClick={() => setOpen(false)}>Assign</Button></div>
        </Dialog>
      </Entry>

      <Entry name="Combobox" use="Pick one from a list you can type to narrow."
        code={`<Combobox label="Line" options={(q) => lines.filter(...)} onPick={(o) => setLine(o.id)} />`}
        doIt="Show a second line (status, stock) so people can tell near-matches apart."
        dont="Use it for fewer than five options. A Select is enough.">
        <Combobox label="Line" placeholder="Find a line" options={(q) => OPTIONS.filter((o) => o.label.toLowerCase().includes(q.toLowerCase()))} onPick={(o) => setPicked(o.label)} />
        <p className="text-xs text-ink-muted">{picked ? `Picked ${picked}` : "Nothing picked yet"}</p>
      </Entry>

      <Entry name="Skeleton" use="The shape of what is loading. Never a spinner for a list."
        code={`<Skeleton className="h-4 w-32" />`}
        doIt="Match the final layout so nothing jumps when data arrives."
        dont="Show a skeleton for more than a few seconds without an error path.">
        <Card className="space-y-3 px-4 py-3">{[0, 1, 2].map((i) => <div key={i} className="flex items-center gap-3"><Skeleton className="h-4 flex-1" /><Skeleton className="h-5 w-20 rounded-full" /></div>)}</Card>
      </Entry>

      <Entry name="NextStep" use="The one thing to do now, and why, when a page has done its job."
        code={`<NextStep title="Review the 3 parts with no spare" why="They stop a line if they fail." action={<Button variant="primary">Review parts</Button>} />`}
        doIt="Offer exactly one step."
        dont="Use it as a banner for news or promotion.">
        <NextStep title="Review the 3 parts with no spare" why="They stop a line if they fail." action={<Button variant="primary">Review parts</Button>} />
      </Entry>

      <Entry name="MetricCard" use="A figure with its unit, period and a trend in words."
        code={`<MetricCard label="Downtime" period="this week" value="212" unit="min" trend="down from 386 min" />`}
        doIt="Always show the unit and the period."
        dont="Show a bare number, or a trend as an arrow alone.">
        <div className="grid grid-cols-2 gap-3">
          <MetricCard label="Downtime" period="this week" value="212" unit="min" trend="down from 386 min" />
          <MetricCard label="Filler line 1" value="Stopped" state="stopped" trend="for 14 min" />
        </div>
      </Entry>
    </div>
  );
}
