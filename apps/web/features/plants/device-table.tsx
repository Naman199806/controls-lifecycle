"use client";
import Link from "next/link";
import { Button, cx, EmptyState, StatusPill, Table, Td, Th } from "@/components/ui/primitives";
import { BandBadge } from "@/features/risk/risk-summary";
import { SparesCell } from "@/features/storeroom/spares-cell";
import type { DeviceRow } from "./device-rows";
import { deviceHref as hrefFor } from "./device-ref";
import { PartChip } from "@/components/parts/part-chip";

const deviceHref = (r: DeviceRow) => hrefFor(r.id);
const slotAddr = (r: DeviceRow) => [r.slot != null ? `Slot ${r.slot}` : null, r.address].filter(Boolean).join(" · ") || "—";

/**
 * Machine devices, risk order. Table at md+, stacked cards below. Row click (or "Check") selects the
 * device for the replacement check; the device name links to its detail page.
 */
export function DeviceTable({ rows, total, selected, onSelect, scoreSort, onScoreSort, onClear }: {
  rows: DeviceRow[]; total: number; selected: string | null; onSelect: (id: string) => void;
  scoreSort: "asc" | "desc" | null; onScoreSort: () => void; onClear: () => void;
}) {
  if (rows.length === 0) {
    return <EmptyState title="No devices match these filters" body={`${total} devices on this machine. Clear the filters to see them all.`}
      action={<Button size="sm" onClick={onClear}>Clear filters</Button>} />;
  }
  return (
    <>
      <div className="hidden md:block">
        <Table>
          <thead>
            <tr>
              <Th>Status</Th>
              <Th>Catalog no.</Th>
              <Th>Device</Th>
              <Th>Vendor</Th>
              <Th>Slot / address</Th>
              <Th>On shelf</Th>
              <Th>Firmware</Th>
              <Th aria-sort={scoreSort === "asc" ? "ascending" : scoreSort === "desc" ? "descending" : "none"}>
                <button type="button" onClick={onScoreSort} className="inline-flex items-center gap-1 uppercase tracking-wide hover:text-ink">
                  Risk<span aria-hidden>{scoreSort === "desc" ? "▼" : scoreSort === "asc" ? "▲" : "↕"}</span>
                </button>
              </Th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} onClick={() => onSelect(r.id)} aria-selected={r.id === selected}
                className={cx("cursor-pointer", r.id === selected ? "bg-accent-soft" : "hover:bg-surface-sunken")}>
                <Td><StatusPill status={r.status} /></Td>
                <Td><PartChip catalog={r.catalog} /></Td>
                <Td>
                  <Link href={deviceHref(r)} onClick={(e) => e.stopPropagation()} className="font-medium text-ink hover:text-accent-strong hover:underline">{r.name}</Link>
                  {r.isController && <span className="ml-1.5 text-xs text-ink-muted">controller</span>}
                  <div className="text-xs text-ink-muted">{r.description ?? "No description"}</div>
                </Td>
                <Td className="text-ink-muted">{r.vendor}</Td>
                <Td className="font-mono text-xs text-ink-muted">{slotAddr(r)}</Td>
                <Td><SparesCell m={r.match} /></Td>
                <Td className="font-mono text-xs">{r.firmware ?? "—"}</Td>
                <Td>{r.band != null ? <BandBadge band={r.band} score={r.score} /> : <span className="text-ink-faint">—</span>}</Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </div>
      <ul className="space-y-2 md:hidden">
        {rows.map((r) => (
          <li key={r.id} className={cx("rounded-lg border bg-surface px-4 py-3 shadow-card", r.id === selected ? "border-accent" : "border-line")}>
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <PartChip catalog={r.catalog} />
                <div><Link href={deviceHref(r)} className="font-medium text-ink underline decoration-line-strong underline-offset-2">{r.name}</Link></div>
                <div className="text-xs text-ink-muted">{r.description ?? "No description"}</div>
              </div>
              <StatusPill status={r.status} />
            </div>
            <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
              <dt className="text-ink-muted">Vendor</dt><dd className="text-ink">{r.vendor}</dd>
              <dt className="text-ink-muted">Slot / address</dt><dd className="font-mono text-ink">{slotAddr(r)}</dd>
              <dt className="text-ink-muted">Firmware</dt><dd className="font-mono text-ink">{r.firmware ?? "—"}</dd>
              <dt className="text-ink-muted">Risk</dt><dd>{r.band != null ? <BandBadge band={r.band} score={r.score} /> : "—"}</dd>
            </dl>
            <div className="mt-2 flex items-center justify-between gap-2">
              <SparesCell m={r.match} />
              <Button size="sm" className="h-10" onClick={() => onSelect(r.id)} aria-pressed={r.id === selected}>Check replacement</Button>
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}
