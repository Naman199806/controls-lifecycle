"use client";
/**
 * My wins (brief 264): what you closed this week and the downtime minutes your projects recovered. Personal only: it
 * is built from your own sign-in, so there is no one else's page to open, no leaderboard and no comparison, and your
 * manager sees it only if you share your one-pager (brief 229). A quiet week says so kindly.
 */
import Link from "next/link";
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Button, Card } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { getMyWins } from "./api";
import { isQuiet, minutesText, newlyVerified, parseSeen, SEEN_KEY, shiftWeek, weekKey, weekLabel } from "./logic";
import { MomentHost, showMoment } from "./moments";

export function MyWinsCard() {
  const thisWeek = weekKey(new Date());
  const [week, setWeek] = useState(thisWeek);
  const { data, error } = useLoad(() => getMyWins(week), [week]);

  // A fix this browser has not told you about yet is worth one quiet line.
  useEffect(() => {
    if (!data || week !== thisWeek) return;
    try {
      const { fresh, seen } = newlyVerified(data, parseSeen(window.localStorage.getItem(SEEN_KEY)));
      if (fresh.length) {
        window.localStorage.setItem(SEEN_KEY, JSON.stringify(seen));
        showMoment("fix_verified", fresh[0].title, fresh.reduce((s, p) => s + p.minutes_per_month, 0));
      }
    } catch { /* storage blocked: no moment, nothing lost */ }
  }, [data, week, thisWeek]);

  return (
    <Card data-testid="my-wins">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1 basis-64">
          <h2 className="text-sm font-semibold text-ink">My wins</h2>
          <p className="mt-0.5 text-xs text-ink-muted">What you closed this week. Only you see this{" "}unless you share your one-pager. Nobody is ranked or compared.</p>
        </div>
        <div className="flex items-center gap-1" role="group" aria-label="Week">
          <Button size="sm" aria-label="Previous week" onClick={() => setWeek((w) => shiftWeek(w, -1))}>←</Button>
          <span data-testid="wins-week" className="min-w-36 text-center text-xs text-ink">{data ? weekLabel(data.start, data.end) : week}</span>
          <Button size="sm" aria-label="Next week" disabled={week >= thisWeek} onClick={() => setWeek((w) => shiftWeek(w, 1))}>→</Button>
        </div>
      </div>
      <div className="px-4 py-3">
        {error != null ? <ErrorNotice error={error} /> : !data ? <p className="text-sm text-ink-muted">Loading…</p>
          : isQuiet(data) ? <p data-testid="wins-quiet" className="text-sm text-ink-muted">{week === thisWeek ? "Nothing closed yet this week. A quiet week is still a week." : "Nothing closed that week."}</p>
          : (
            <>
              <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4" data-testid="wins-counts">
                {data.items.map((i) => (
                  <li key={i.key} className="rounded-md border border-line px-3 py-2">
                    <p className="text-2xl font-semibold tabular-nums text-ink" data-testid={`wins-${i.key}`}>{i.count}</p>
                    <p className="text-xs text-ink-muted">{i.href ? <Link href={i.href} className="underline underline-offset-2">{i.label}</Link> : i.label}</p>
                  </li>
                ))}
              </ul>
              {data.recovered_minutes_per_month !== null && (
                <div className="mt-3 rounded-md bg-surface-sunken px-3 py-2" data-testid="wins-recovered">
                  <p className="text-sm text-ink"><span className="font-semibold tabular-nums">{minutesText(data.recovered_minutes_per_month)}</span> of downtime recovered on lines you worked on.</p>
                  <ul className="mt-1 text-xs text-ink-muted">
                    {data.recovered_projects.map((p) => <li key={p.href}><Link href={p.href} className="underline underline-offset-2">{p.title}</Link>: {minutesText(p.minutes_per_month)}</li>)}
                  </ul>
                  <details className="mt-1 text-xs text-ink-muted">
                    <summary className="cursor-pointer underline underline-offset-2">How is this measured?</summary>
                    <p className="mt-1" data-testid="wins-explain">{data.explain}</p>
                  </details>
                </div>
              )}
            </>
          )}
      </div>
      <MomentHost />
    </Card>
  );
}
