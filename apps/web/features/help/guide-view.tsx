"use client";
/** Brief 288: Settings > Set up a plant. The admin guide from admin-guide.ts, one step at a time, with a tick per step
 *  kept on this device. It only links to pages; nothing here changes plant data. */
import Link from "next/link";
import { useSyncExternalStore } from "react";
import { Badge, Card, CardHeader } from "@/components/ui/primitives";
import { ADMIN_GUIDE, ADMIN_GUIDE_INTRO, ADMIN_GUIDE_TITLE } from "./admin-guide";

const KEY = "rl:setup-guide-done";
const listeners = new Set<() => void>();
const read = () => { try { return window.localStorage.getItem(KEY) ?? ""; } catch { return ""; } };
const subscribe = (f: () => void) => { listeners.add(f); return () => { listeners.delete(f); }; };

function toggle(id: string) {
  const done = new Set(read().split(",").filter(Boolean));
  if (!done.delete(id)) done.add(id);
  try { window.localStorage.setItem(KEY, [...done].join(",")); } catch { /* private mode: the tick just does not stick */ }
  listeners.forEach((f) => f());
}

export function GuideView() {
  const raw = useSyncExternalStore(subscribe, read, () => "");
  const done = new Set(raw.split(",").filter(Boolean));
  return (
    <div className="space-y-4" data-testid="setup-guide">
      <div>
        <h2 className="text-lg font-semibold text-ink">{ADMIN_GUIDE_TITLE}</h2>
        <p className="mt-1 max-w-prose text-sm text-ink-muted">{ADMIN_GUIDE_INTRO}</p>
        <p className="mt-1 text-xs text-ink-faint" data-testid="guide-progress">{done.size} of {ADMIN_GUIDE.length} steps done</p>
      </div>
      <nav aria-label="Steps" className="flex flex-wrap gap-2 print:hidden">
        {ADMIN_GUIDE.map((s) => (
          <a key={s.id} href={`#${s.id}`} className="rounded-md border border-line px-2 py-1 text-xs text-ink-muted hover:text-ink">{s.title}</a>
        ))}
      </nav>
      {ADMIN_GUIDE.map((s) => (
        <Card key={s.id}>
          <div id={s.id} data-guide-step={s.id}>
            <CardHeader title={s.title} subtitle={s.why} actions={done.has(s.id) ? <Badge tone="success">Done</Badge> : undefined} />
            <div className="space-y-3 px-4 pb-4 text-sm text-ink">
              <ol className="list-decimal space-y-1 pl-5">{s.doThis.map((d) => <li key={d}>{d}</li>)}</ol>
              <p className="text-ink-muted">Check: {s.check}</p>
              <div className="flex flex-wrap items-center gap-3 print:hidden">
                <Link href={s.href} className="inline-flex min-h-11 items-center rounded-md bg-accent px-3 text-sm font-medium text-accent-ink md:min-h-9">Open {s.page}</Link>
                <label className="inline-flex min-h-11 items-center gap-2 md:min-h-9">
                  <input type="checkbox" checked={done.has(s.id)} onChange={() => toggle(s.id)} className="size-4" />
                  Mark step done
                </label>
              </div>
            </div>
          </div>
        </Card>
      ))}
      <button type="button" onClick={() => window.print()} className="min-h-11 rounded-md border border-line px-3 text-sm text-ink-muted hover:text-ink print:hidden md:min-h-9">Print</button>
    </div>
  );
}
