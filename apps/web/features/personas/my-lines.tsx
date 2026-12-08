"use client";
/**
 * Settings › My lines (brief 104 addendum): an engineer owns several lines and picks them here (also the first-login
 * prompt). New picks show "unconfirmed" until an owner or admin confirms or overrides them in Settings › Team.
 */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { loadAllLines } from "./all-lines";
import { usePersona } from "./persona-provider";

export function MyLinesPanel() {
  const { profile, setMyLines } = usePersona();
  const lines = useLoad(loadAllLines, []);
  const [edited, setPicked] = useState<Set<string> | null>(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const picked = edited ?? (profile ? new Set(profile.lines.map((l) => l.line_id)) : null);

  if (lines.error != null) return <ErrorNotice error={lines.error} />;
  if (!lines.data || !profile || !picked) return <SkeletonRows rows={4} label="Loading lines" />;
  const plants = [...new Set(lines.data.map((l) => l.plant))].sort((a, b) => a.localeCompare(b));
  const toggle = (id: string) => { const n = new Set(picked!); if (n.has(id)) n.delete(id); else n.add(id); setPicked(n); setSaved(false); };
  const save = async () => {
    setError(null);
    try { await setMyLines([...picked!]); setSaved(true); } catch (e) { setError(e); }
  };
  return (
    <Card>
      <CardHeader title="My lines" subtitle="Pick every line you own. The app opens on the first one, and Lines lists yours first. An owner or admin confirms your picks." />
      <div className="space-y-5 p-4 pt-0">
        {error != null && <ErrorNotice error={error} />}
        {plants.map((p) => (
          <fieldset key={p}>
            <legend className="mb-2 text-sm font-semibold text-ink">{p}</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              {lines.data!.filter((l) => l.plant === p).map((l) => {
                const row = profile.lines.find((x) => x.line_id === l.id);
                return (
                  <label key={l.id} className="flex min-h-11 items-center gap-3 rounded-md border border-line px-3 py-2 text-sm hover:border-line-strong">
                    <input type="checkbox" className="size-4 accent-[var(--color-accent)]" checked={picked.has(l.id)} onChange={() => toggle(l.id)} />
                    <span className="min-w-0 flex-1 truncate text-ink">{l.name}</span>
                    {row && <Badge tone={row.confirmed === false ? "neutral" : "success"}>{row.confirmed === false ? "Unconfirmed" : row.role === "owner" ? "Confirmed" : "Works on"}</Badge>}
                  </label>
                );
              })}
            </div>
          </fieldset>
        ))}
        <div className="flex items-center gap-3">
          <Button variant="primary" onClick={() => void save()}>Save my lines</Button>
          <span role="status" className="text-sm text-ink-muted">{saved ? `Saved: ${picked!.size} line${picked!.size === 1 ? "" : "s"}.` : ""}</span>
        </div>
      </div>
    </Card>
  );
}
