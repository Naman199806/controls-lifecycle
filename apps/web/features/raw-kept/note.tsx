"use client";
/** "The raw values were removed on <date>, your setting is N days", on a page that would otherwise just show less. */
import { useEffect, useState } from "react";
import { useRawKeptT } from "@/lib/i18n/rawkept";
import { removedValues, type Removed } from "./api";
import { day, reaching } from "./logic";

export default function RawKeptNote({ lineId, connectionId, since, hours }: { lineId?: string; connectionId?: string; since?: string | null; hours?: number }) {
  const { t, locale } = useRawKeptT();
  const [data, setData] = useState<Removed | null>(null);
  const [from, setFrom] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    // a note only: a failed read must not put an error over the page it explains
    removedValues(lineId).then((d) => {
      if (!live) return;
      setFrom(hours ? new Date(Date.now() - hours * 3_600_000).toISOString() : null);
      setData(d);
    }, () => {});
    return () => { live = false; };
  }, [lineId, hours]);
  const items = data ? reaching(data.items, since ?? from, connectionId) : [];
  if (!data || items.length === 0) return null;
  return (
    <div role="note" data-raw-removed className="rounded-md border border-line bg-surface px-4 py-2 text-sm text-ink">
      {items.slice(0, 3).map((i) => (
        <p key={i.connection_id}>{t(data.raw_days === 1 ? "rawkept.removedOne" : "rawkept.removed", { name: i.label, before: day(i.removed_before, locale), on: day(i.removed_on, locale), days: data.raw_days })}</p>
      ))}
      <p className="text-ink-muted">{t("rawkept.kept")}</p>
    </div>
  );
}
