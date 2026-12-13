"use client";
/** The daily meeting (brief 180): the same handover for every shift of the last 24 h, the SQDC tiles, and a list
 *  of decisions and owners the team types. Decisions are the line's meeting actions (stored, carried over). */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Input } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { addMeetingAction, getMeetingBoard, getShiftReport } from "./api";
import { buildHandover, dailyWindow, handoverText } from "./handover";
import { HandoverSections } from "./handover-view";
import { sortActions } from "./logic";
import { SqdcTiles } from "./sqdc-tiles";
import type { ShiftOverview } from "./types";

export function DayView({ lineId, lineName, overview }: { lineId: string; lineName: string; overview: ShiftOverview }) {
  const shifts = dailyWindow(overview.reports, overview.now);
  const ids = shifts.map((s) => s.id).join(",");
  const reports = useLoad(() => Promise.all(shifts.map((s) => getShiftReport(s.id))), [ids]);
  const board = useLoad(() => getMeetingBoard(lineId, lineName), [lineId, lineName]);
  const [what, setWhat] = useState("");
  const [owner, setOwner] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [copied, setCopied] = useState(false);

  async function add() {
    setBusy(true);
    setError(null);
    try {
      await addMeetingAction(lineId, { title: what.trim(), owner_name: owner.trim() || null, category: "other" });
      setWhat(""); setOwner(""); board.reload();
    } catch (e) { setError(e); } finally { setBusy(false); }
  }
  const text = () => (reports.data ?? []).map((r) => handoverText(r, buildHandover(r))).join("\n")
    + "\nDecisions and owners\n" + (board.data ? sortActions(board.data.actions).filter((a) => a.state !== "done" && a.state !== "cancelled")
      .map((a) => `- ${a.title} (${a.owner_name ?? "no owner"})`).join("\n") : "");
  async function copy() {
    try { await navigator.clipboard.writeText(text()); setCopied(true); setTimeout(() => setCopied(false), 2000); } catch { /* ignore */ }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 print:hidden">
        <p className="text-sm text-ink-muted">All shifts that ended in the last 24 hours, and the decisions taken at the meeting.</p>
        <div className="flex gap-2"><Button onClick={copy} aria-live="polite">{copied ? "Copied" : "Copy as text"}</Button><Button onClick={() => window.print()}>Print</Button></div>
      </div>
      {board.data && <SqdcTiles tiles={board.data.tiles} />}
      {reports.error != null ? <ErrorNotice error={reports.error} />
        : !reports.data ? <SkeletonRows rows={4} label="Loading the shifts" />
        : reports.data.length === 0 ? <p className="text-sm text-ink-muted">No shift ended in the last 24 hours.</p>
        : reports.data.map((r) => (
          <section key={r.id} aria-label={`Shift ${r.shift_name} handover`} className="space-y-2">
            <h2 className="text-base font-semibold text-ink">Shift {r.shift_name} · {r.shift_day} <Badge tone={r.status === "acknowledged" ? "success" : "neutral"}>{r.status}</Badge></h2>
            <HandoverSections report={r} h={buildHandover(r)} />
          </section>
        ))}
      <Card>
        <CardHeader title="Decisions and owners" subtitle="Type what was decided and who owns it. Open items carry over to the next meeting." />
        {error != null && <ErrorNotice error={error} />}
        {board.data && (
          <ul aria-label="Decisions and owners" className="divide-y divide-line">
            {sortActions(board.data.actions).filter((a) => a.state !== "cancelled").map((a) => (
              <li key={a.id} className="flex flex-wrap items-center gap-2 px-4 py-2 text-sm">
                <span className="text-ink">{a.title}</span>
                <Badge tone={a.state === "overdue" ? "danger" : a.state === "done" ? "success" : "neutral"}>{a.state}</Badge>
                <span className="text-ink-muted">{a.owner_name ?? "no owner"}</span>
              </li>
            ))}
          </ul>
        )}
        <form className="flex flex-wrap items-end gap-2 border-t border-line px-4 py-3 print:hidden"
          onSubmit={(e) => { e.preventDefault(); if (what.trim()) void add(); }}>
          <label className="min-w-56 flex-1 text-sm text-ink">Decision
            <Input className="mt-1" value={what} onChange={(e) => setWhat(e.target.value)} maxLength={300} /></label>
          <label className="text-sm text-ink">Owner
            <Input className="mt-1" value={owner} onChange={(e) => setOwner(e.target.value)} maxLength={120} /></label>
          <Button type="submit" variant="primary" disabled={busy || !what.trim()}>Add decision</Button>
        </form>
      </Card>
    </div>
  );
}
