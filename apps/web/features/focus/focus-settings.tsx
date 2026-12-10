"use client";
/** Settings > Pilot focus (brief 141): turn the five-item sidebar on or off for the whole company, see why it is
 *  there, and preview what each persona's sidebar shows. Focus changes the menu, never access. */
import Link from "next/link";
import { useState } from "react";
import { Icon } from "@/components/shell/icons";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { usePersona } from "@/features/personas/persona-provider";
import type { Persona } from "@/features/personas/logic";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import { getFocus, resetFocus, setFocus } from "./api";
import { focusLine, focusNav } from "./items";
import { sourceLabel } from "./logic";
import type { FocusSetting } from "./types";

function SwitchCard({ s, onChanged }: { s: FocusSetting; onChanged: (s: FocusSetting) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function run(fn: () => Promise<FocusSetting>) {
    setBusy(true); setError(null);
    try { onChanged(await fn()); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <Card>
      <CardHeader title="Pilot focus" subtitle="One line, one problem, five things on screen"
        actions={<Badge tone={s.enabled ? "success" : "neutral"}>{s.enabled ? "On" : "Off"}</Badge>} />
      <div className="space-y-3 px-4 py-3">
        <p className="text-sm text-ink">{sourceLabel(s)}.</p>
        {s.pilot_line_name && <p className="text-sm text-ink-muted">Pilot line: <span className="font-medium text-ink">{s.pilot_line_name}</span></p>}
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" disabled={busy || !s.can_edit} onClick={() => void run(() => setFocus(!s.enabled))}>
            {s.enabled ? "Turn focus off" : "Turn focus on"}
          </Button>
          {s.source === "admin" && (
            <Button disabled={busy || !s.can_edit} onClick={() => void run(resetFocus)}>Use the default</Button>
          )}
        </div>
        {!s.can_edit && <p className="text-xs text-ink-faint">Only an owner or admin can change this. It applies to everyone in the company.</p>}
        {s.can_edit && <p className="text-xs text-ink-faint">Applies to everyone in the company. The default is on while the company has a pilot, off otherwise.</p>}
        {error != null && <ErrorNotice error={error} />}
      </div>
    </Card>
  );
}

function WhyFive({ s, lineId }: { s: FocusSetting; lineId: string | null }) {
  const nav = focusNav("engineer", { admin: true, lineId });
  return (
    <Card>
      <CardHeader title="Why only five?" />
      <div className="space-y-3 px-4 py-3 text-sm">
        <p className="text-ink-muted">{s.why}</p>
        <ol className="space-y-2">
          {nav.items.map((i) => (
            <li key={i.key} className="flex items-start gap-3">
              <Icon name={i.icon} className="mt-0.5 size-4 shrink-0 text-ink-muted" />
              <span><Link href={i.href} className="font-medium text-ink underline-offset-2 hover:underline">{i.label}</Link>
                <span className="text-ink-muted"> · {i.hint}</span></span>
            </li>
          ))}
          <li className="flex items-start gap-3">
            <Icon name="more" className="mt-0.5 size-4 shrink-0 text-ink-muted" />
            <span><span className="font-medium text-ink">More</span><span className="text-ink-muted"> · {nav.more.map((m) => m.label).join(", ")}</span></span>
          </li>
        </ol>
        <p className="text-xs text-ink-faint">Nothing is removed or locked: every page still opens from its link, from search, and from More.</p>
      </div>
    </Card>
  );
}

const PREVIEW: { persona: Persona; admin: boolean; title: string }[] = [
  { persona: "engineer", admin: true, title: "Line owner" },
  { persona: "maintenance", admin: false, title: "Maintenance tech" },
];

function Preview({ lineId }: { lineId: string | null }) {
  return (
    <Card>
      <CardHeader title="What the sidebar shows" subtitle="With focus on, by person" />
      <div className="grid gap-4 px-4 py-3 sm:grid-cols-2">
        {PREVIEW.map((p) => {
          const nav = focusNav(p.persona, { admin: p.admin, lineId });
          return (
            <div key={p.persona} className="rounded-lg bg-sidebar p-3" aria-label={`${p.title} sidebar preview`}>
              <p className="mb-2 px-2 text-[11px] font-medium uppercase tracking-wider text-sidebar-ink/60">{p.title}</p>
              <ul className="space-y-0.5">
                {nav.items.map((i) => (
                  <li key={i.key} className="flex h-9 items-center gap-3 rounded-md px-2 text-sm text-sidebar-ink">
                    <Icon name={i.icon} className="size-4 shrink-0 text-sidebar-ink/80" />{i.label}
                  </li>
                ))}
                <li className="flex h-9 items-center gap-3 rounded-md px-2 text-sm text-sidebar-ink">
                  <Icon name="more" className="size-4 shrink-0 text-sidebar-ink/80" />More
                  <span className="ml-auto text-xs tabular-nums text-sidebar-ink/60">{nav.more.length}</span>
                </li>
              </ul>
            </div>
          );
        })}
      </div>
    </Card>
  );
}

export function FocusSettingsView({ s, onChanged, homeLineId }: { s: FocusSetting; onChanged: (s: FocusSetting) => void; homeLineId: string | null }) {
  const lineId = focusLine(s.pilot_line_id, homeLineId);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-ink">Pilot focus</h2>
          <p className="mt-0.5 text-sm text-ink-muted">Show only what the pilot is about: stops on one line, fixed faster and coming back less.</p>
        </div>
        {!API_CONFIGURED && <Badge tone="info">Sample data</Badge>}
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <div className="space-y-4">
          <SwitchCard s={s} onChanged={onChanged} />
          <Preview lineId={lineId} />
        </div>
        <WhyFive s={s} lineId={lineId} />
      </div>
    </div>
  );
}

export function FocusSettings() {
  const { homeLineId } = usePersona();
  const got = useLoad(() => getFocus(), []);
  const [override, setOverride] = useState<FocusSetting | null>(null);
  const s = override ?? got.data;
  if (got.error != null) return <ErrorNotice error={got.error} />;
  if (!s) return <SkeletonRows rows={5} label="Loading pilot focus" />;
  return <FocusSettingsView s={s} homeLineId={homeLineId} onChanged={setOverride} />;
}
