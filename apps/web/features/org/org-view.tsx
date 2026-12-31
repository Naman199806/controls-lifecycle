"use client";
/** Settings > Org (brief 223): who reports to whom, in which department, and what each position owns. The server only
 *  sends what you may see: your own reporting line, plus the dotted-line work on lines and projects you own. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { PageSkeleton } from "@/components/ui/skeleton";
import { Badge, Button, Card, cx } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { NextStep } from "@/features/empty-states";
import { Notice } from "@/features/tenants/settings-ui";
import { API_CONFIGURED } from "@/lib/api";
import { getOrg, movePosition } from "./api";
import { canMove } from "./logic";
import { DepartmentsPanel, HealthPanel, ImportPanel, OrgList } from "./panels";
import { PositionDialog } from "./position-dialog";
import { OrgChart } from "./org-chart";
import { OrgTree } from "./tree";
import type { PositionView } from "./types";
import { MayRead, NotForYou } from "@/features/access/may-read";

type Tab = "chart" | "tree" | "list" | "import" | "health" | "departments";

export function OrgSettings() {
  const { data: view, error, reload } = useLoad(getOrg, []);
  const [tab, setTab] = useState<Tab>("chart");
  const [open, setOpen] = useState<{ position: PositionView | null } | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [fail, setFail] = useState<unknown>(null);

  if (error != null) return <ErrorNotice error={error} />;
  if (!view) return <PageSkeleton shape="table" label="Loading the org chart" />;

  const saved = (message: string) => { setOpen(null); setNote(message); setFail(null); reload(); };
  async function move(id: string, to: string | null) {
    setNote(null); setFail(null);
    if (!view || !canMove(view.positions, id, to)) { setFail("That would make a reporting loop."); return; }
    try { await movePosition(id, to); saved("Moved, with everyone under them."); } catch (e) { setFail(e); }
  }
  const tabs: [Tab, string][] = [["chart", "Chart"], ["tree", "Tree"], ["list", "List"],
    ...(view.me.can_edit ? [["import", "Import CSV"] as [Tab, string]] : []),
    ...(view.me.sees_all ? [["health", "Org health"] as [Tab, string]] : []), ["departments", "Departments"]];
  const show = (p: PositionView) => setOpen({ position: p });

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0 flex-1 basis-72">
          <h2 className="text-sm font-semibold text-ink">Org chart</h2>
          <p className="mt-0.5 text-xs text-ink-muted">
            {view.me.sees_all ? "Everyone in the company." : "You and the people who report to you, directly or further down."}
            {!API_CONFIGURED && " Sample company, not real people."}
          </p>
        </div>
        {view.me.can_edit && <Button onClick={() => setOpen({ position: null })}>Add position</Button>}
      </div>
      <div role="tablist" aria-label="Org views" className="flex gap-1 overflow-x-auto border-b border-line px-3">
        {tabs.map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
            className={cx("min-h-10 whitespace-nowrap border-b-2 px-3 text-sm", tab === id ? "border-accent font-semibold text-ink" : "border-transparent text-ink-muted")}>
            {label}
          </button>
        ))}
      </div>
      <div className="space-y-3 px-4 py-3">
        {note && <Notice tone="success" role="status">{note}</Notice>}
        {fail != null && <ErrorNotice error={fail} />}
        {tab === "chart" && (view.positions.length
          ? <OrgChart view={view} canEdit={view.me.can_edit} onOpen={show} onChanged={reload} />
          : <NextStep step="importOrg" title="No positions yet" why="The org chart decides who owns each line and who sees what."
              allowed={view.me.can_edit} onAction={() => setTab("import")} />)}
        {tab === "tree" && (view.positions.length
          ? <OrgTree positions={view.positions} departments={view.departments} canEdit={view.me.can_edit} onOpen={show} onMove={move} />
          : <NextStep step="importOrg" title="No positions yet" why="The org chart decides who owns each line and who sees what."
              allowed={view.me.can_edit} onAction={() => setTab("import")} />)}
        {tab === "list" && <OrgList view={view} onOpen={show} />}
        {tab === "import" && <ImportPanel onApplied={saved} />}
        {tab === "health" && <MayRead read="/org/health" otherwise={<NotForYou />}><HealthPanel /></MayRead>}
        {tab === "departments" && <DepartmentsPanel view={view} onSaved={saved} />}
        {view.dotted_work.length > 0 && (
          <section aria-label="Dotted-line work">
            <h3 className="text-sm font-semibold text-ink">Working on your lines and projects</h3>
            <p className="text-xs text-ink-muted">They report elsewhere. You see only their work on what you own.</p>
            <ul className="mt-2 space-y-1 text-sm">
              {view.dotted_work.map((w) => (
                <li key={w.user_id} className="flex flex-wrap items-center gap-2">
                  <span className="text-ink">{w.name}</span><span className="text-ink-muted">{w.title}</span>
                  {w.dotted_lines.map((l) => <Badge key={l.target_id}>{l.label}</Badge>)}
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
      {open && <PositionDialog key={open.position?.id ?? "new"} view={view} position={open.position} onClose={() => setOpen(null)} onSaved={saved} />}
    </Card>
  );
}
