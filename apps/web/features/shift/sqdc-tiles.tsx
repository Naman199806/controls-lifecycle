/** SQDC tiles: Safety, Quality, Delivery, Cost. Red / green / no data from the line's fixed thresholds (rules.shift);
 *  each tile says its status in words and shows the rule. `big` is the meeting-room TV size. */
import { Badge, Card, cx } from "@/components/ui/primitives";
import { tileTone, trendLetter } from "./logic";
import type { Tile, TileKey, TileStatus, TrendDay } from "./types";
import { NamedTable } from "@/components/ui/named-table";

const BORDER: Record<TileStatus, string> = {
  red: "border-l-danger", green: "border-l-success", no_data: "border-l-line-strong",
};

export function SqdcTiles({ tiles, big = false }: { tiles: Tile[]; big?: boolean }) {
  return (
    <div className={cx("grid gap-4", big ? "grid-cols-2 xl:grid-cols-4" : "grid-cols-2 lg:grid-cols-4")}>
      {tiles.map((t) => {
        const tone = tileTone(t.status);
        return (
          <Card key={t.key} className={cx("border-l-4 px-4 py-3", BORDER[t.status])} aria-label={`${t.label}: ${tone.text}`}>
            <div className="flex items-center justify-between gap-2">
              <span className={cx("font-semibold text-ink", big ? "text-2xl" : "text-sm")}>{t.label}</span>
              <Badge tone={tone.tone}>{tone.text}</Badge>
            </div>
            <div className={cx("mt-2 font-semibold tabular-nums",
              t.status === "red" ? "text-danger" : t.status === "green" ? "text-success" : "text-ink-faint",
              big ? "text-6xl" : "text-3xl")}>{t.display}</div>
            <div className={cx("text-ink-muted", big ? "text-lg" : "text-xs")}>{t.unit}</div>
            {t.reasons.length > 0 && (
              <ul className={cx("mt-2 space-y-0.5 text-ink", big ? "text-lg" : "text-xs")}>
                {t.reasons.map((r) => <li key={r}>{r}</li>)}
              </ul>
            )}
            {!big && <p className="mt-2 text-xs leading-snug text-ink-faint" title={t.source}>Rule: {t.rule}</p>}
          </Card>
        );
      })}
    </div>
  );
}

const KEYS: TileKey[] = ["safety", "quality", "delivery", "cost"];
const CELL: Record<TileStatus, string> = {
  red: "bg-danger-soft text-danger", green: "bg-success-soft text-success", no_data: "bg-surface-sunken text-ink-faint",
};

/** Seven days by four letters: ✓ on target, ✕ off target, – no data. */
export function TrendGrid({ days, big = false }: { days: TrendDay[]; big?: boolean }) {
  return (
    <div className="overflow-x-auto">
      <NamedTable className={cx("w-full border-separate border-spacing-1 text-center tabular-nums", big ? "text-lg" : "text-xs")}>
        <caption className="sr-only">SQDC status per day, last 7 days</caption>
        <thead>
          <tr>
            <th scope="col" className="w-20 text-left font-medium text-ink-muted">Day</th>
            {KEYS.map((k) => <th key={k} scope="col" className="font-medium text-ink-muted">{k[0]}</th>)}
          </tr>
        </thead>
        <tbody>
          {days.map((d) => (
            <tr key={d.day}>
              <th scope="row" className="whitespace-nowrap text-left font-normal text-ink-muted">{d.day.slice(5)}</th>
              {KEYS.map((k) => (
                <td key={k} className={cx("rounded font-semibold", big ? "h-10" : "h-7", CELL[d.statuses[k]])}
                  aria-label={`${k} ${d.statuses[k].replace("_", " ")}`}>{trendLetter(d.statuses[k])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </NamedTable>
    </div>
  );
}
