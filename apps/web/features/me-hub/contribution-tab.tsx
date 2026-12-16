"use client";
/** My own 229 record and one-pager: the same components /people/{id} shows my manager. The switch is theirs too. */
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ErrorNotice } from "@/components/ui/error-notice";
import { cx } from "@/components/ui/primitives";
import { getSettings } from "@/features/contribution/api";
import { periodOptions } from "@/features/contribution/logic";
import { OnePagerView } from "@/features/contribution/one-pager-view";
import { RecordView } from "@/features/contribution/record-view";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { contributionHref, recordKind } from "./logic";

export function ContributionTab() {
  const q = useSearchParams();
  const router = useRouter();
  const view = recordKind(q.get("view"));
  const period = q.get("period") ?? periodOptions(new Date())[0].key;
  const { data, error } = useLoad(getSettings, []);
  if (error != null) return <ErrorNotice error={error} />;
  if (!data) return <SkeletonRows rows={8} label="Loading your record" />;
  const View = view === "one-pager" ? OnePagerView : RecordView;
  return (
    <div className="space-y-3">
      <nav aria-label="Contribution view" className="flex gap-2 print:hidden">
        {(["record", "one-pager"] as const).map((v) => (
          <Link key={v} href={contributionHref(v, period)} aria-current={v === view ? "page" : undefined}
            className={cx("inline-flex min-h-11 items-center rounded-full border px-3 text-sm", v === view ? "border-accent text-ink" : "border-line text-ink-muted")}>
            {v === "record" ? "My record" : "My one-pager"}
          </Link>
        ))}
      </nav>
      <View personId={data.me} period={period} onPeriod={(p) => router.replace(contributionHref(view, p))} />
    </div>
  );
}
