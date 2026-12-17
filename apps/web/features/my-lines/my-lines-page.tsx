"use client";
/** /my-lines (brief 233): one card per line I own, "needs me most" first, by a rule written on the page. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, PageHeader } from "@/components/ui/primitives";
import { PageSkeleton } from "@/components/ui/skeleton";
import { NextStep } from "@/features/empty-states";
import { useLoad } from "@/features/plants/use-load";
import { getMyLines, MY_LINES_USES_API, setWeeklySummary } from "./api";
import { LineCard } from "./line-card";

export function MyLinesView() {
  const { data, error } = useLoad(getMyLines, []);
  const [weekly, setWeekly] = useState<boolean | null>(null);
  const [failed, setFailed] = useState<unknown>(null);

  async function toggle(on: boolean) {
    setWeekly(on);
    try { setWeekly(await setWeeklySummary(on)); setFailed(null); } catch (e) { setWeekly(!on); setFailed(e); }
  }

  return (
    <div className="mx-auto max-w-[1100px] space-y-4">
      <PageHeader title="My lines" description="The lines your position owns, the one that needs you most first."
        actions={!MY_LINES_USES_API && <Badge tone="info">Sample data</Badge>} />
      {failed != null && <ErrorNotice error={failed} />}
      {error != null ? <ErrorNotice error={error} /> : !data ? <PageSkeleton shape="cards" label="Loading your lines" /> :
        data.lines.length === 0 ? (
          <NextStep step="importOrg" title="You own no lines yet" why="Lines are given to positions in the org chart. Yours then show here, the one that needs you most first."
            more={<ButtonLink href="/lines">All lines</ButtonLink>} />
        ) : (
          <>
            <label className="flex min-h-11 items-center gap-2 text-sm text-ink md:min-h-0">
              <input type="checkbox" checked={weekly ?? data.weekly_summary} onChange={(e) => toggle(e.target.checked)} />
              Send me this every Monday morning
            </label>
            <div className="text-xs text-ink-muted" data-testid="rule">
              <p>{data.rule}</p>
              <p>{data.normal_rule}</p>
            </div>
            {data.lines.map((card) => <LineCard key={card.line_id} card={card} />)}
          </>
        )}
    </div>
  );
}
